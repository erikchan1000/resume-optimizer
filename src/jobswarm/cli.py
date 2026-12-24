"""JSON-first CLI entrypoint for JobSwarm tools invoked by agy agents."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

from jobswarm import get_repo_root
from jobswarm.browser import inspect_ats_form, stage_ats_application
from jobswarm.db import EXTERNAL_ATS_ANSWER_GUIDELINES, JobSwarmDB
from jobswarm.dedupe import detect_board_from_url
from jobswarm.flows import AtsFlow, FlowReplayResult, list_flows, load_flow, replay_flow, save_flow
from jobswarm.ingest import RawJobPosting, fetch_board_jobs, fetch_url_jd, ingest_postings
from jobswarm.models import BoardEntry, TailoredResume
from jobswarm.otp import ping_otp_bridge, wait_for_otp
from jobswarm.profile import (
    find_unset_answer_fields,
    get_missing_onboarding_answers,
    load_application_answers,
    load_boards,
    load_effective_targeting,
    load_experience_bank,
    load_targeting,
    parse_answer_scalar,
    update_application_answers,
)
from jobswarm.render import render_resume_docx, render_resume_pdf
from jobswarm.verify import build_semantic_diff, verify_tailored_resume

_BOARD_PROVIDERS = ["greenhouse", "lever", "ashby", "rippling", "workable", "smartrecruiters", "custom"]


def _emit(payload: Any, *, exit_code: int = 0) -> None:
    print(json.dumps(payload, indent=2, default=str))
    if exit_code != 0:
        raise SystemExit(exit_code)


def cmd_init(_: argparse.Namespace) -> None:
    root = get_repo_root()
    bank = load_experience_bank(root)
    answers = load_application_answers(root)
    policy = load_targeting(root)
    boards = load_boards(root)
    with JobSwarmDB(repo_root=root) as db:
        boards_seeded = db.seed_boards_from_yaml(boards.boards)
        targeting_seeded = db.seed_targeting_from_yaml(policy)
        context_seeded = db.seed_candidate_context_from_yaml(root / "profile" / "candidate_context.yaml")
        effective = load_effective_targeting(db, root)
        summary = db.status_summary()
    _emit(
        {
            "ok": True,
            "repo_root": str(root),
            "experience_entries": len(bank.experience),
            "project_entries": len(bank.projects),
            "boards_configured": len(boards.boards),
            "boards_seeded": boards_seeded,
            "targeting_seeded": targeting_seeded,
            "candidate_context_seeded": context_seeded,
            "unset_application_answers": find_unset_answer_fields(answers),
            "missing_onboarding_answers": get_missing_onboarding_answers(answers),
            "db": summary,
        }
    )


def cmd_profile_check(_: argparse.Namespace) -> None:
    root = get_repo_root()
    bank = load_experience_bank(root)
    answers = load_application_answers(root)
    policy = load_targeting(root)
    unset = find_unset_answer_fields(answers)
    missing_onboarding = get_missing_onboarding_answers(answers)
    _emit(
        {
            "ok": True,
            "candidate": bank.contact.name,
            "experience_bullet_ids": [b.id for e in bank.experience for b in e.bullets],
            "project_bullet_ids": [b.id for p in bank.projects for b in p.bullets],
            "work_authorization": answers.work_authorization.model_dump(),
            "legal": answers.legal.model_dump(),
            "passport_country": answers.identity.passport_country,
            "unset_application_answers": unset,
            "missing_onboarding_answers": missing_onboarding,
            "default_submit_mode": policy.submit_policy.default_mode,
        }
    )


def cmd_profile_set(args: argparse.Namespace) -> None:
    root = get_repo_root()
    updates: dict[str, Any] = {}
    if args.json:
        raw_arg = args.json.strip()
        parsed = json.loads(raw_arg) if raw_arg.startswith("{") else json.loads(Path(raw_arg).read_text(encoding="utf-8"))
        if not isinstance(parsed, dict):
            raise ValueError("--json payload must be a JSON object")
        updates.update(parsed)
    for item in args.field or []:
        if "=" not in item:
            raise ValueError(f"--field must be formatted as section.key=value, got {item!r}")
        key, raw_val = item.split("=", 1)
        updates[key.strip()] = parse_answer_scalar(raw_val)

    saved = update_application_answers(updates, repo_root=root)
    _emit(
        {
            "ok": True,
            "application_answers": saved.model_dump(),
            "unset_application_answers": find_unset_answer_fields(saved),
            "missing_onboarding_answers": get_missing_onboarding_answers(saved),
        }
    )


def cmd_discover(args: argparse.Namespace) -> None:
    root = get_repo_root()
    results: list[dict[str, Any]] = []
    with JobSwarmDB(repo_root=root) as db:
        policy = load_effective_targeting(db, root)
        if args.provider and args.slug and args.company:
            board_list: list[dict[str, Any]] = [
                {"company": args.company, "provider": args.provider, "slug": args.slug, "board_url": ""}
            ]
        else:
            board_list = db.list_boards(enabled_only=True)
            if not board_list:
                db.seed_boards_from_yaml(load_boards(root).boards)
                board_list = db.list_boards(enabled_only=True)
            if args.company:
                board_list = [b for b in board_list if b["company"].lower() == args.company.lower()]
                if not board_list:
                    _emit({"ok": False, "error": f"No enabled board configured for company {args.company!r}"}, exit_code=1)

        for board in board_list:
            board_id = board.get("id")
            try:
                postings = fetch_board_jobs(board, db=db, policy=policy)
                stats = ingest_postings(postings, db=db, policy=policy)
                if board_id is not None:
                    db.update_board_sync_stats(int(board_id), job_count=int(stats["fetched"]), error=None)
                results.append({"company": board["company"], "provider": board["provider"], "ok": True, **stats})
            except Exception as exc:
                if board_id is not None:
                    db.update_board_sync_stats(int(board_id), job_count=0, error=str(exc))
                results.append({"company": board["company"], "provider": board["provider"], "ok": False, "error": str(exc)})

    _emit({"ok": all(r["ok"] for r in results), "boards": results})


def cmd_add_job(args: argparse.Namespace) -> None:
    root = get_repo_root()
    with JobSwarmDB(repo_root=root) as db:
        policy = load_effective_targeting(db, root)
        if args.jd_file:
            jd_text = Path(args.jd_file).read_text(encoding="utf-8")
        elif args.url:
            jd_text = fetch_url_jd(args.url, db=db, policy=policy)
        else:
            raise ValueError("Provide either --jd-file or --url")

        posting = RawJobPosting(
            company=args.company,
            provider=args.provider,
            external_id=args.external_id,
            title=args.title,
            location=args.location,
            url=args.url or f"file://{Path(args.jd_file).resolve()}",
            apply_url=args.apply_url,
            jd_text=jd_text,
            raw_metadata={"source": "add-job"},
        )
        stats = ingest_postings([posting], db=db, policy=policy)
    _emit({"ok": True, **stats})


def cmd_list(args: argparse.Namespace) -> None:
    root = get_repo_root()
    with JobSwarmDB(repo_root=root) as db:
        rows = db.list_jobs(status=args.status, company=args.company, limit=args.limit)
    _emit({"ok": True, "count": len(rows), "jobs": rows})


def cmd_get_job(args: argparse.Namespace) -> None:
    root = get_repo_root()
    with JobSwarmDB(repo_root=root) as db:
        if args.compact:
            bundle = db.get_compact_job_bundle(args.job_id, max_jd_chars=args.max_jd_chars)
        else:
            bundle = db.get_job_bundle(args.job_id)
    _emit({"ok": True, "job": bundle})


def cmd_triage_save(args: argparse.Namespace) -> None:
    root = get_repo_root()
    matched = [k.strip() for k in args.matched.split(",") if k.strip()] if args.matched else []
    missing = [k.strip() for k in args.missing.split(",") if k.strip()] if args.missing else []
    with JobSwarmDB(repo_root=root) as db:
        policy = load_effective_targeting(db, root)
        res = db.save_triage(
            args.job_id,
            score=args.score,
            rationale=args.rationale,
            matched_keywords=matched,
            missing_keywords=missing,
            min_score=policy.thresholds.min_triage_score,
            actor=args.actor,
        )
    _emit({"ok": True, **res})


def cmd_triage_batch(args: argparse.Namespace) -> None:
    root = get_repo_root()
    raw = json.loads(Path(args.verdicts_json).read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError("verdicts_json must contain a JSON array of triage verdict objects")
    with JobSwarmDB(repo_root=root) as db:
        policy = load_effective_targeting(db, root)
        results = db.save_triage_batch(
            raw,
            min_score=policy.thresholds.min_triage_score,
            actor=args.actor,
        )
    _emit({"ok": True, "count": len(results), "results": results})


def cmd_tailor_verify(args: argparse.Namespace) -> None:
    root = get_repo_root()
    bank = load_experience_bank(root)
    raw = json.loads(Path(args.resume_json).read_text(encoding="utf-8"))
    tailored = TailoredResume.model_validate(raw)

    report = verify_tailored_resume(tailored, bank)
    if not report.ok:
        _emit(
            {
                "ok": False,
                "stage": "truth_verification",
                "verification": report.model_dump(),
            },
            exit_code=2,
        )

    semantic_diff = build_semantic_diff(tailored, bank)

    with JobSwarmDB(repo_root=root) as db:
        bundle = db.get_job_bundle(args.job_id)
        run_dir = Path(bundle["run_dir"])
        run_dir.mkdir(parents=True, exist_ok=True)
        saved_json = run_dir / "tailored_resume.json"
        saved_json.write_text(tailored.model_dump_json(indent=2), encoding="utf-8")

        layout = render_resume_pdf(tailored, run_dir)
        docx_path: Path | None = None
        if args.also_docx:
            docx_path = render_resume_docx(tailored, run_dir / "Erik_Chan_Resume.docx")

        db.register_artifact(args.job_id, kind="tailored_json", path=saved_json)
        db.register_artifact(
            args.job_id,
            kind="resume_pdf",
            path=Path(layout.pdf_path),
            metadata={
                "page_count": layout.page_count,
                "extracted_chars": layout.extracted_char_count,
                "vertical_fill_pct": layout.vertical_fill_pct,
                "orphan_count": len(layout.orphan_lines),
            },
        )
        db.register_artifact(args.job_id, kind="resume_png", path=Path(layout.png_path))
        if docx_path is not None:
            db.register_artifact(args.job_id, kind="resume_docx", path=docx_path)

        if not layout.ok:
            db.transition_status(
                args.job_id,
                "tailored",
                actor="verify-gate",
                payload={"layout_errors": layout.errors},
            )
            _emit(
                {
                    "ok": False,
                    "stage": "layout_verification",
                    "verification": report.model_dump(),
                    "layout": layout.model_dump(),
                    "semantic_diff": semantic_diff,
                },
                exit_code=3,
            )

        transition = db.transition_status(
            args.job_id,
            "verified",
            actor="verify-gate",
            payload={
                "pdf_sha256": layout.pdf_sha256,
                "page_count": layout.page_count,
                "vertical_fill_pct": layout.vertical_fill_pct,
            },
        )

    _emit(
        {
            "ok": True,
            "verification": report.model_dump(),
            "layout": layout.model_dump(),
            "semantic_diff": semantic_diff,
            "transition": transition,
        }
    )


def cmd_browser_inspect(args: argparse.Namespace) -> None:
    root = get_repo_root()
    with JobSwarmDB(repo_root=root) as db:
        policy = load_effective_targeting(db, root)
        bundle = db.get_job_bundle(args.job_id)
        run_dir = Path(bundle["run_dir"])
        target_url = bundle["apply_url"] or bundle["url"]
        result = inspect_ats_form(
            url=target_url,
            out_dir=run_dir,
            db=db,
            policy=policy,
            headless=not args.headed,
            cdp_url=args.cdp_url,
            repo_root=root,
        )
        db.register_artifact(args.job_id, kind="form_spec", path=Path(result["spec_path"]))
        db.register_artifact(args.job_id, kind="form_inspect_png", path=Path(result["screenshot_path"]))
        if result["blocker"] is not None:
            db.add_side_question(
                args.job_id,
                category="blocker",
                question=result["blocker"],
                context={"url": result["url"], "screenshot": result["screenshot_path"]},
                block_application=True,
            )
    _emit(result, exit_code=0 if result["ok"] else 4)


def cmd_browser_stage(args: argparse.Namespace) -> None:
    root = get_repo_root()
    fills = json.loads(Path(args.fills_json).read_text(encoding="utf-8"))
    if not isinstance(fills, list):
        raise ValueError("fills_json must contain a JSON array of fill instructions")

    with JobSwarmDB(repo_root=root) as db:
        policy = load_effective_targeting(db, root)
        allowed_cap, co_applied, co_cap, co_name = db.check_company_application_cap(args.job_id, policy)
        if not allowed_cap:
            _emit(
                {
                    "ok": False,
                    "error": f"Company '{co_name}' already reached max_applications_per_company cap ({co_applied}/{co_cap})",
                },
                exit_code=4,
            )
        bundle = db.get_job_bundle(args.job_id)
        pdf_art = db.latest_artifact(args.job_id, "resume_pdf")
        if pdf_art is None:
            _emit({"ok": False, "error": "No verified resume_pdf artifact registered for this job"}, exit_code=1)
        assert pdf_art is not None

        target_url = bundle["apply_url"] or bundle["url"]
        try:
            receipt = stage_ats_application(
                url=target_url,
                field_fills=fills,
                resume_pdf_path=Path(pdf_art["path"]),
                out_dir=Path(bundle["run_dir"]),
                db=db,
                policy=policy,
                submit=args.submit,
                submit_selector=args.submit_selector,
                headless=not args.headed,
                cdp_url=args.cdp_url,
                repo_root=root,
            )
        except Exception:
            raise

        if receipt.get("receipt_path"):
            db.register_artifact(args.job_id, kind="apply_receipt", path=Path(receipt["receipt_path"]))
        if receipt.get("staged_screenshot"):
            db.register_artifact(args.job_id, kind="staged_png", path=Path(receipt["staged_screenshot"]))
        if receipt.get("confirmation_screenshot"):
            db.register_artifact(
                args.job_id, kind="confirmation_png", path=Path(receipt["confirmation_screenshot"])
            )

        if receipt.get("blocker"):
            db.add_side_question(
                args.job_id,
                category="blocker",
                question=str(receipt["blocker"]),
                context={"url": target_url},
                block_application=True,
            )
        elif receipt["submitted"]:
            db.transition_status(args.job_id, "applied", actor="apply-agent", payload={"mode": "auto"})
        else:
            if receipt["ok"]:
                db.transition_status(args.job_id, "staged", actor="apply-agent", payload={"mode": "stage"})

    _emit(receipt, exit_code=0 if receipt["ok"] else 4)


def cmd_flow_save(args: argparse.Namespace) -> None:
    root = get_repo_root()
    raw = json.loads(Path(args.flow_json).read_text(encoding="utf-8"))
    flow = AtsFlow.model_validate(raw)
    saved_path = save_flow(flow, repo_root=root)
    _emit(
        {
            "ok": True,
            "provider": flow.provider,
            "company": flow.company,
            "steps_count": len(flow.steps),
            "path": str(saved_path),
        }
    )


def cmd_flow_list(_: argparse.Namespace) -> None:
    root = get_repo_root()
    flows = list_flows(repo_root=root)
    _emit({"ok": True, "count": len(flows), "flows": flows})


def cmd_flow_replay(args: argparse.Namespace) -> None:
    root = get_repo_root()
    answers = load_application_answers(root)
    custom_answers: dict[str, Any] = {}
    if args.custom_answers:
        loaded = json.loads(Path(args.custom_answers).read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            raise ValueError("custom_answers file must contain a JSON object")
        custom_answers = loaded

    with JobSwarmDB(repo_root=root) as db:
        policy = load_effective_targeting(db, root)
        allowed_cap, co_applied, co_cap, co_name = db.check_company_application_cap(args.job_id, policy)
        if not allowed_cap:
            _emit(
                {
                    "ok": False,
                    "flow_found": False,
                    "outcome": "error",
                    "error": f"Company '{co_name}' already reached max_applications_per_company cap ({co_applied}/{co_cap})",
                },
                exit_code=4,
            )
        bundle = db.get_job_bundle(args.job_id)
        found = load_flow(bundle["provider"], bundle["company"], repo_root=root)
        if found is None:
            res = FlowReplayResult(
                ok=False,
                flow_found=False,
                outcome="no_flow",
                error=f"No static flow found for provider={bundle['provider']!r} company={bundle['company']!r}",
            )
            _emit(res.model_dump(), exit_code=4)

        assert found is not None
        flow, flow_path = found
        pdf_art = db.latest_artifact(args.job_id, "resume_pdf")
        if pdf_art is None:
            _emit({"ok": False, "flow_found": True, "outcome": "error", "error": "No verified resume_pdf artifact"}, exit_code=1)
        assert pdf_art is not None

        target_url = bundle["apply_url"] or bundle["url"]
        try:
            res = replay_flow(
                flow,
                url=target_url,
                answers=answers,
                custom_answers=custom_answers,
                resume_pdf_path=Path(pdf_art["path"]),
                out_dir=Path(bundle["run_dir"]),
                db=db,
                policy=policy,
                flow_path=flow_path,
                submit=args.submit,
                headless=not args.headed,
                cdp_url=args.cdp_url,
                repo_root=root,
            )
        except Exception:
            raise

        if res.receipt_path and Path(res.receipt_path).is_file():
            db.register_artifact(args.job_id, kind="apply_receipt", path=Path(res.receipt_path))
        if res.screenshot_path and Path(res.screenshot_path).is_file():
            art_kind = "confirmation_png" if res.submitted else "staged_png"
            db.register_artifact(args.job_id, kind=art_kind, path=Path(res.screenshot_path))

        if res.blocker:
            db.add_side_question(
                args.job_id,
                category="blocker",
                question=res.blocker,
                context={"url": target_url, "flow_path": str(flow_path)},
                block_application=True,
            )
        elif res.submitted:
            db.transition_status(
                args.job_id,
                "applied",
                actor="flow-replay",
                payload={"mode": "auto", "flow_path": str(flow_path)},
            )
        else:
            if res.ok and res.outcome == "staged":
                db.transition_status(
                    args.job_id,
                    "staged",
                    actor="flow-replay",
                    payload={"mode": "stage", "flow_path": str(flow_path)},
                )

    _emit(res.model_dump(), exit_code=0 if res.ok else 4)


def cmd_ask_question(args: argparse.Namespace) -> None:
    root = get_repo_root()
    with JobSwarmDB(repo_root=root) as db:
        res = db.add_side_question(
            args.job_id,
            category=args.category,
            question=args.question,
            context={"note": args.note} if args.note else {},
            block_application=not args.no_block,
        )
    _emit({"ok": True, **res})


def cmd_questions(args: argparse.Namespace) -> None:
    root = get_repo_root()
    with JobSwarmDB(repo_root=root) as db:
        items = db.list_side_questions(status=args.status)
    _emit({"ok": True, "count": len(items), "questions": items})


def cmd_answer_question(args: argparse.Namespace) -> None:
    root = get_repo_root()
    with JobSwarmDB(repo_root=root) as db:
        res = db.answer_side_question(args.question_id, args.answer)
    _emit({"ok": True, **res})


def cmd_record_outcome(args: argparse.Namespace) -> None:
    root = get_repo_root()
    with JobSwarmDB(repo_root=root) as db:
        res = db.transition_status(
            args.job_id,
            args.status,
            actor=args.actor,
            payload={"note": args.note} if args.note else {},
        )
    _emit({"ok": True, **res})


def cmd_lesson_add(args: argparse.Namespace) -> None:
    root = get_repo_root()
    with JobSwarmDB(repo_root=root) as db:
        res = db.add_lesson(
            kind=args.kind,
            cue=args.cue,
            action=args.action,
            evidence_ref=args.evidence_ref,
            scope_company=args.company,
        )
    _emit({"ok": True, **res})


def cmd_lesson_list(args: argparse.Namespace) -> None:
    root = get_repo_root()
    with JobSwarmDB(repo_root=root) as db:
        items = db.list_lessons(company=args.company, include_retired=args.include_retired)
    _emit({"ok": True, "count": len(items), "lessons": items})


def cmd_lesson_status(args: argparse.Namespace) -> None:
    root = get_repo_root()
    with JobSwarmDB(repo_root=root) as db:
        res = db.set_lesson_status(args.lesson_id, args.status)
    _emit({"ok": True, **res})


def cmd_status(_: argparse.Namespace) -> None:
    root = get_repo_root()
    with JobSwarmDB(repo_root=root) as db:
        policy = load_effective_targeting(db, root)
        summary = db.status_summary()
    _emit({"ok": True, **summary})


def cmd_check_dedupe(args: argparse.Namespace) -> None:
    root = get_repo_root()
    with JobSwarmDB(repo_root=root) as db:
        policy = load_effective_targeting(db, root)
        res = db.check_dedupe(
            url=args.url,
            provider=args.provider,
            external_id=args.external_id,
            company=args.company,
            title=args.title,
            cooldown_days=policy.thresholds.reapply_cooldown_days,
        )
    _emit({"ok": True, **res})


def cmd_board_add(args: argparse.Namespace) -> None:
    root = get_repo_root()
    detected = detect_board_from_url(args.url)
    provider = args.provider or detected["provider"]
    slug = args.slug or detected["slug"]
    company = args.company or detected["company"]
    board_url = detected["board_url"] or args.url
    with JobSwarmDB(repo_root=root) as db:
        board = db.upsert_board(
            company=company,
            provider=provider,
            slug=slug,
            board_url=board_url,
            enabled=not args.disabled,
            auto_detected=bool(args.provider is None and args.slug is None),
        )
    _emit({"ok": True, "board": board})


def cmd_board_list(args: argparse.Namespace) -> None:
    root = get_repo_root()
    with JobSwarmDB(repo_root=root) as db:
        boards = db.list_boards(enabled_only=args.enabled_only)
    _emit({"ok": True, "count": len(boards), "boards": boards})


def cmd_filter_show(_: argparse.Namespace) -> None:
    root = get_repo_root()
    with JobSwarmDB(repo_root=root) as db:
        row = db.get_active_targeting_filter()
        if row is None:
            policy = load_targeting(root)
            _emit({"ok": True, "source": "targeting.yaml", "filter": policy.model_dump()})
            return
    _emit({"ok": True, "source": "postgres", "filter": row})


def cmd_filter_set(args: argparse.Namespace) -> None:
    root = get_repo_root()
    raw_arg = args.payload.strip()
    if raw_arg.startswith("{"):
        payload = json.loads(raw_arg)
    else:
        payload = json.loads(Path(raw_arg).read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("filter-set payload must be a JSON object")

    with JobSwarmDB(repo_root=root) as db:
        fallback = load_effective_targeting(db, root)
        saved = db.upsert_targeting_filter(
            name=str(payload.get("name", "default")),
            is_active=bool(payload.get("is_active", True)),
            include_titles=list(payload.get("include_titles", fallback.target_titles.include_keywords)),
            exclude_titles=list(payload.get("exclude_titles", fallback.target_titles.exclude_keywords)),
            preferred_locations=list(payload.get("preferred_locations", fallback.locations.preferred_cities)),
            exclude_locations=list(payload.get("exclude_locations", fallback.locations.exclude_locations)),
            allow_remote=bool(payload.get("allow_remote", fallback.locations.allow_remote)),
            company_blocklist=list(payload.get("company_blocklist", fallback.companies.blocklist)),
            priority_companies=list(payload.get("priority_companies", fallback.companies.priority)),
            must_have_keywords=list(payload.get("must_have_keywords", [])),
            nice_to_have_keywords=list(payload.get("nice_to_have_keywords", [])),
            min_triage_score=float(payload.get("min_triage_score", fallback.thresholds.min_triage_score)),
            reapply_cooldown_days=int(payload.get("reapply_cooldown_days", fallback.thresholds.reapply_cooldown_days)),
            max_applications_per_company=int(
                payload.get("max_applications_per_company", fallback.thresholds.max_applications_per_company)
            ),
            min_host_delay_seconds=float(payload.get("min_host_delay_seconds", fallback.thresholds.min_host_delay_seconds)),
            submit_default_mode=str(payload.get("submit_default_mode", fallback.submit_policy.default_mode)),
            source=str(payload.get("source", "manual")),
            seed_role_text=payload.get("seed_role_text"),
        )
    _emit({"ok": True, "filter": saved})


def cmd_migrate_sqlite(args: argparse.Namespace) -> None:
    root = get_repo_root()
    sqlite_path = Path(args.path) if args.path else (root / "data" / "jobswarm.db")
    with JobSwarmDB(repo_root=root) as db:
        stats = db.migrate_from_sqlite(sqlite_path)
    _emit({"ok": True, "sqlite_path": str(sqlite_path), "migrated": stats})


def cmd_distill_profile(args: argparse.Namespace) -> None:
    import importlib

    try:
        distill_mod = importlib.import_module("jobswarm.distill")
    except ImportError as exc:
        _emit({"ok": False, "error": f"jobswarm.distill is not available yet: {exc}"}, exit_code=1)
        return

    root = get_repo_root()
    seed_role_text: str | None = args.seed_role
    if args.seed_file:
        seed_role_text = Path(args.seed_file).read_text(encoding="utf-8")

    bank = load_experience_bank(root)
    saved_filter = None
    with JobSwarmDB(repo_root=root) as db:
        fallback = load_effective_targeting(db, root)
        distilled = distill_mod.distill_filters_from_resume(
            bank,
            seed_job_text=seed_role_text,
            current_policy=fallback,
        )
        result = distilled.model_dump()
        if args.save:
            payload = distilled.to_filter_payload(
                name="default",
                source="resume_auto",
                seed_role_text=seed_role_text,
                current_policy=fallback,
            )
            saved_filter = db.upsert_targeting_filter(**payload)
    _emit({"ok": True, "distilled": result, "saved_filter": saved_filter})


def cmd_rescope(args: argparse.Namespace) -> None:
    root = get_repo_root()
    with JobSwarmDB(repo_root=root) as db:
        policy = load_effective_targeting(db, root)
        stats = db.rescope_discovered_jobs(policy, include_triaged=args.include_triaged)
    _emit({"ok": True, **stats})


def cmd_context_show(_: argparse.Namespace) -> None:
    root = get_repo_root()
    with JobSwarmDB(repo_root=root) as db:
        prompts = db.list_context_prompts()
        achievements = db.list_achievements()
        rendered_block = db.render_candidate_context_block()
    answered_count = sum(1 for p in prompts if str(p.get("answer") or "").strip())
    _emit(
        {
            "ok": True,
            "answered_count": answered_count,
            "total_prompts": len(prompts),
            "external_answer_guidelines": EXTERNAL_ATS_ANSWER_GUIDELINES,
            "rendered_context_block": rendered_block,
            "prompts": prompts,
            "achievements": achievements,
        }
    )


def cmd_context_answer(args: argparse.Namespace) -> None:
    root = get_repo_root()
    with JobSwarmDB(repo_root=root) as db:
        updated = db.set_context_prompt_answer(args.prompt_key, args.answer)
    _emit({"ok": True, "prompt": updated})


def cmd_context_achievement_add(args: argparse.Namespace) -> None:
    root = get_repo_root()
    tags = [t.strip() for t in args.tags.split(",") if t.strip()] if args.tags else []
    with JobSwarmDB(repo_root=root) as db:
        saved = db.upsert_achievement(
            slug=args.slug,
            title=args.title,
            project_or_company=args.project,
            timeframe=args.timeframe,
            category=args.category,
            summary=args.summary,
            technical_details=args.technical_details,
            impact=args.impact,
            truth_caveats=args.truth_caveats,
            tags=tags,
            source_ref=args.source_ref,
        )
    _emit({"ok": True, "achievement": saved})


def cmd_otp_ping(_: argparse.Namespace) -> None:
    root = get_repo_root()
    res = ping_otp_bridge(repo_root=root)
    _emit({"ok": True, **res.model_dump()})


def cmd_wait_for_otp(args: argparse.Namespace) -> None:
    root = get_repo_root()
    since_epoch = args.since if args.since is not None else int(time.time()) - 30
    if args.no_db:
        res = wait_for_otp(
            since_epoch=since_epoch,
            hints=args.hint,
            db=None,
            provider=args.provider,
            company=args.company,
            timeout_s=args.timeout,
            poll_interval_s=args.poll_interval,
            repo_root=root,
        )
    else:
        with JobSwarmDB(repo_root=root) as db:
            res = wait_for_otp(
                since_epoch=since_epoch,
                hints=args.hint,
                db=db,
                provider=args.provider,
                company=args.company,
                timeout_s=args.timeout,
                poll_interval_s=args.poll_interval,
                repo_root=root,
            )
    _emit({"ok": True, **res.model_dump()})


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="jobswarm", description="JobSwarm deterministic agent toolbelt")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="Initialize dual-graph SQLite DB and validate profile files").set_defaults(func=cmd_init)
    sub.add_parser("profile-check", help="Validate profile YAML and list unset answer fields").set_defaults(func=cmd_profile_check)

    ps = sub.add_parser(
        "profile-set",
        help="Validate and save onboarding answers (work_authorization, sponsorship, passport_country, legal) to profile/application_answers.yaml",
    )
    ps.add_argument(
        "--field",
        action="append",
        default=None,
        help="Dotted assignment section.key=value (repeatable, e.g. --field work_authorization.requires_sponsorship=false --field legal.non_compete=false)",
    )
    ps.add_argument("--json", default=None, help="JSON object string or path to JSON file of answer updates")
    ps.set_defaults(func=cmd_profile_set)

    d = sub.add_parser("discover", help="Fetch jobs from ATS boards and apply Scope Gate")
    d.add_argument("--company", help="Filter boards.yaml by company, or name ad-hoc company")
    d.add_argument("--provider", choices=_BOARD_PROVIDERS)
    d.add_argument("--slug", help="Board slug when using --provider")
    d.set_defaults(func=cmd_discover)

    a = sub.add_parser("add-job", help="Ingest a single job from --url or --jd-file")
    a.add_argument("--company", required=True)
    a.add_argument("--title", required=True)
    a.add_argument("--location", default="Remote")
    a.add_argument("--provider", default="manual")
    a.add_argument("--external-id", default=None)
    a.add_argument("--url", default=None)
    a.add_argument("--apply-url", default=None)
    a.add_argument("--jd-file", default=None)
    a.set_defaults(func=cmd_add_job)

    ls = sub.add_parser("list", help="List jobs in the dual-graph ledger")
    ls.add_argument("--status", default=None)
    ls.add_argument("--company", default=None)
    ls.add_argument("--limit", type=int, default=50)
    ls.set_defaults(func=cmd_list)

    gj = sub.add_parser("get-job", help="Get job metadata, nonce-framed JD, lessons, and artifacts")
    gj.add_argument("job_id", type=int)
    gj.add_argument("--compact", action="store_true", help="Strip JD boilerplate and return lean bundle")
    gj.add_argument("--max-jd-chars", type=int, default=6000)
    gj.set_defaults(func=cmd_get_job)

    ts = sub.add_parser("triage-save", help="Record triage score and advance to triaged or skipped")
    ts.add_argument("job_id", type=int)
    ts.add_argument("--score", type=float, required=True)
    ts.add_argument("--rationale", required=True)
    ts.add_argument("--matched", default="", help="Comma-separated matched keywords")
    ts.add_argument("--missing", default="", help="Comma-separated missing keywords")
    ts.add_argument("--actor", default="triage-agent")
    ts.set_defaults(func=cmd_triage_save)

    tb = sub.add_parser("triage-batch", help="Atomically persist a JSON array of triage verdicts")
    tb.add_argument("verdicts_json", help="Path to JSON file containing list of verdict dicts")
    tb.add_argument("--actor", default="triage-batch-agent")
    tb.set_defaults(func=cmd_triage_batch)

    tv = sub.add_parser("tailor-verify", help="Verify tailored JSON truth receipts, render 1-page PDF+PNG")
    tv.add_argument("job_id", type=int)
    tv.add_argument("resume_json")
    tv.add_argument("--also-docx", action="store_true")
    tv.set_defaults(func=cmd_tailor_verify)

    bi = sub.add_parser("browser-inspect", help="Inspect ATS form fields across all frames (Docker CDP or local)")
    bi.add_argument("job_id", type=int)
    bi.add_argument("--headed", action="store_true", help="Opt-in visible local window when not using Docker CDP")
    bi.add_argument("--cdp-url", default=None, help="Override JOBSWARM_CDP_URL (pass 'local' to force local Chrome)")
    bi.set_defaults(func=cmd_browser_inspect)

    bs = sub.add_parser("browser-stage", help="Fill ATS form + upload tailored PDF + capture receipt")
    bs.add_argument("job_id", type=int)
    bs.add_argument("fills_json")
    bs.add_argument("--submit", action="store_true", help="Actually click submit (default stops at staged)")
    bs.add_argument("--submit-selector", default=None)
    bs.add_argument("--headed", action="store_true", help="Opt-in visible local window when not using Docker CDP")
    bs.add_argument("--cdp-url", default=None, help="Override JOBSWARM_CDP_URL (pass 'local' to force local Chrome)")
    bs.set_defaults(func=cmd_browser_stage)

    fs = sub.add_parser("flow-save", help="Validate and save a static replayable AtsFlow JSON")
    fs.add_argument("flow_json")
    fs.set_defaults(func=cmd_flow_save)

    sub.add_parser("flow-list", help="List saved static ATS action flows").set_defaults(func=cmd_flow_list)

    fr = sub.add_parser("flow-replay", help="Deterministically replay a cached static AtsFlow (0 LLM nav tokens)")
    fr.add_argument("job_id", type=int)
    fr.add_argument("--submit", action="store_true")
    fr.add_argument("--headed", action="store_true")
    fr.add_argument("--cdp-url", default=None, help="Override JOBSWARM_CDP_URL (pass 'local' to force local Chrome)")
    fr.add_argument("--custom-answers", default=None, help="Optional JSON object mapping custom.<key> -> answer")
    fr.set_defaults(func=cmd_flow_replay)

    aq = sub.add_parser("ask-question", help="Record a human side-question / blocker for an application")
    aq.add_argument("job_id", type=int)
    aq.add_argument("--category", required=True, choices=["missing_profile", "custom_question", "blocker", "approval"])
    aq.add_argument("--question", required=True)
    aq.add_argument("--note", default=None)
    aq.add_argument("--no-block", action="store_true")
    aq.set_defaults(func=cmd_ask_question)

    qs = sub.add_parser("questions", help="List side questions")
    qs.add_argument("--status", default="open", choices=["open", "answered", "dismissed"])
    qs.set_defaults(func=cmd_questions)

    ans = sub.add_parser("answer-question", help="Answer an open side question")
    ans.add_argument("question_id", type=int)
    ans.add_argument("--answer", required=True)
    ans.set_defaults(func=cmd_answer_question)

    ro = sub.add_parser("record-outcome", help="Update application outcome status")
    ro.add_argument("job_id", type=int)
    ro.add_argument("--status", required=True)
    ro.add_argument("--note", default=None)
    ro.add_argument("--actor", default="human")
    ro.set_defaults(func=cmd_record_outcome)

    la = sub.add_parser("lesson-add", help="Add an evidence-gated cross-run lesson (ARTEX Loop B)")
    la.add_argument("--kind", required=True, choices=["positive", "negative", "caution"])
    la.add_argument("--cue", required=True)
    la.add_argument("--action", required=True)
    la.add_argument("--evidence-ref", required=True)
    la.add_argument("--company", default=None)
    la.set_defaults(func=cmd_lesson_add)

    ll = sub.add_parser("lesson-list", help="List evidence-gated lessons")
    ll.add_argument("--company", default=None)
    ll.add_argument("--include-retired", action="store_true")
    ll.set_defaults(func=cmd_lesson_list)

    ls_st = sub.add_parser("lesson-status", help="Set lesson status (owner action)")
    ls_st.add_argument("lesson_id", type=int)
    ls_st.add_argument("--status", required=True, choices=["candidate", "adopted", "retired"])
    ls_st.set_defaults(func=cmd_lesson_status)

    sub.add_parser("status", help="Show dual-graph pipeline dashboard summary").set_defaults(func=cmd_status)

    cd = sub.add_parser("check-dedupe", help="Check whether a job URL/ID/company+title already exists")
    cd.add_argument("--url", default=None)
    cd.add_argument("--provider", default=None)
    cd.add_argument("--external-id", default=None)
    cd.add_argument("--company", default=None)
    cd.add_argument("--title", default=None)
    cd.set_defaults(func=cmd_check_dedupe)

    ba = sub.add_parser("board-add", help="Auto-detect and upsert a dynamic job board URL")
    ba.add_argument("--url", required=True)
    ba.add_argument("--company", default=None)
    ba.add_argument("--provider", choices=_BOARD_PROVIDERS, default=None)
    ba.add_argument("--slug", default=None)
    ba.add_argument("--disabled", action="store_true")
    ba.set_defaults(func=cmd_board_add)

    bl = sub.add_parser("board-list", help="List configured job boards in PostgreSQL")
    bl.add_argument("--enabled-only", action="store_true")
    bl.set_defaults(func=cmd_board_list)

    sub.add_parser("filter-show", help="Show active targeting filter from PostgreSQL").set_defaults(func=cmd_filter_show)

    fs_set = sub.add_parser("filter-set", help="Upsert active targeting filter from JSON string or file")
    fs_set.add_argument("payload", help="JSON object string or path to JSON file")
    fs_set.set_defaults(func=cmd_filter_set)

    ms = sub.add_parser("migrate-sqlite", help="Import existing SQLite dual-graph DB into PostgreSQL")
    ms.add_argument("path", nargs="?", default=None, help="Path to SQLite DB (default: data/jobswarm.db)")
    ms.set_defaults(func=cmd_migrate_sqlite)

    dp = sub.add_parser("distill-profile", help="Distill targeting filters from experience_bank.yaml (+ optional seed role)")
    dp.add_argument("--seed-role", default=None, help="Optional seed role title or JD snippet")
    dp.add_argument("--seed-file", default=None, help="Optional file containing seed JD text")
    dp.add_argument("--save", action="store_true", help="Persist distilled filter as active in PostgreSQL")
    dp.set_defaults(func=cmd_distill_profile)

    rs = sub.add_parser("rescope", help="Re-evaluate Scope Gate across discovered/scoped_out jobs")
    rs.add_argument("--include-triaged", action="store_true", help="Also re-evaluate triaged jobs")
    rs.set_defaults(func=cmd_rescope)

    sub.add_parser("context-show", help="Show candidate discovery prompts and verified achievements").set_defaults(
        func=cmd_context_show
    )

    ca = sub.add_parser("context-answer", help="Save an answer to a candidate discovery prompt")
    ca.add_argument("prompt_key")
    ca.add_argument("--answer", required=True)
    ca.set_defaults(func=cmd_context_answer)

    caa = sub.add_parser("context-achievement-add", help="Upsert a verified engineering achievement")
    caa.add_argument("--slug", required=True)
    caa.add_argument("--title", required=True)
    caa.add_argument("--project", required=True)
    caa.add_argument("--category", required=True)
    caa.add_argument("--summary", required=True)
    caa.add_argument("--timeframe", default="")
    caa.add_argument("--technical-details", default="")
    caa.add_argument("--impact", default="")
    caa.add_argument("--truth-caveats", default="")
    caa.add_argument("--tags", default="", help="Comma-separated tags")
    caa.add_argument("--source-ref", default="")
    caa.set_defaults(func=cmd_context_achievement_add)

    sub.add_parser("otp-ping", help="Ping Gmail Apps Script OTP bridge and verify label/auth").set_defaults(
        func=cmd_otp_ping
    )

    wo = sub.add_parser("wait-for-otp", help="Poll Gmail Apps Script OTP bridge for a verification code")
    wo.add_argument("--since", type=int, default=None, help="Unix epoch lower bound (default: now - 30s)")
    wo.add_argument("--hint", action="append", default=None, help="Sender/subject/company hint (repeatable)")
    wo.add_argument("--provider", default=None, help="ATS provider hint / metadata")
    wo.add_argument("--company", default=None, help="Company hint / metadata")
    wo.add_argument("--timeout", type=float, default=60.0, help="Max wait seconds (default: 60)")
    wo.add_argument("--poll-interval", type=float, default=3.0, help="Seconds between polls (default: 3)")
    wo.add_argument("--no-db", action="store_true", help="Skip PostgreSQL consume-once tracking")
    wo.set_defaults(func=cmd_wait_for_otp)

    return p


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        args.func(args)
    except SystemExit:
        raise
    except Exception as exc:
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, indent=2), file=sys.stderr)
        raise SystemExit(1)
