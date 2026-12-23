"""Unit tests for Resume Auto-Distiller and Custom Career Page HTML Extractor."""

from __future__ import annotations

from pathlib import Path

from jobswarm.distill import (
    DistilledFilters,
    distill_filters_from_resume,
    extract_custom_board_jobs,
)
from jobswarm.models import (
    BulletSource,
    ContactInfo,
    EducationItem,
    ExperienceBank,
    ExperienceItem,
)
from jobswarm.profile import load_experience_bank, load_targeting

REPO_ROOT = Path(__file__).resolve().parents[1]


def _make_synthetic_bank() -> ExperienceBank:
    return ExperienceBank(
        contact=ContactInfo(
            name="Alex Rivera",
            email="alex@example.com",
            phone="(415) 555-0100",
            location="San Francisco, CA",
            linkedin="https://linkedin.com/in/alex",
            github="https://github.com/alex",
        ),
        experience=[
            ExperienceItem(
                id="exp-acme",
                company="Acme Robotics",
                location="San Francisco, CA",
                dates="Jan 2025 - Present",
                role="Senior Backend Engineer",
                tech_stack=["Go", "PostgreSQL", "Kafka", "Kubernetes"],
                bullets=[
                    BulletSource(
                        id="exp-acme-1",
                        text="Architected distributed Go microservices with Kafka event streams and PostgreSQL multi-tenant storage.",
                        tags=["distributed-systems", "go", "kafka", "postgresql"],
                    ),
                ],
            ),
            ExperienceItem(
                id="exp-ancient",
                company="Ancient Corp",
                location="Austin, TX",
                dates="Jan 2020 - Dec 2022",
                role="Software Engineer",
                tech_stack=["Python", "AWS", "Docker"],
                bullets=[
                    BulletSource(
                        id="exp-ancient-1",
                        text="Built Python REST APIs deployed on AWS ECS and Docker.",
                        tags=["python", "aws", "backend"],
                    ),
                ],
            ),
        ],
        projects=[],
        skills={
            "Languages": ["Go", "Python", "SQL"],
            "Infra": ["Kubernetes", "Docker", "AWS", "Kafka"],
        },
        education=[
            EducationItem(
                id="edu-1",
                school="UT Austin",
                degree="BS Computer Science",
                dates="2016 - 2020",
                gpa="3.80",
            )
        ],
    )


def test_distill_erik_resume_only_blocks_current_employers_and_infers_profile() -> None:
    bank = load_experience_bank(REPO_ROOT)
    result = distill_filters_from_resume(bank)

    assert isinstance(result, DistilledFilters)
    assert result.inferred_seniority == "senior"
    assert result.allow_remote is True
    assert result.min_triage_score == 7.0

    # Auto-blocks current (Chartflow) and immediately prior (Stackline) employers
    assert "chartflow" in result.company_blocklist
    assert "stackline" in result.company_blocklist
    assert "breaking hits" not in result.company_blocklist
    assert "edenspiekermann" not in result.company_blocklist

    # Priority companies never overlap with blocklist
    assert not (set(result.priority_companies) & set(result.company_blocklist))

    # Senior IC titles included; Staff/Principal, interns, managers, mobile, hardware excluded
    assert "senior software engineer" in result.include_titles
    assert "staff software engineer" not in result.include_titles
    assert "senior backend" in result.include_titles
    assert "senior full-stack" in result.include_titles
    assert "senior ai engineer" in result.include_titles
    for excluded in ("staff", "principal", "intern", "manager", "engineering manager", "ios", "android", "hardware", "firmware"):
        assert excluded in result.exclude_titles

    # Location anchored to San Jose / Bay Area + Seattle/LA history + US Remote
    for loc in ("san jose", "san francisco", "bay area", "seattle", "remote", "united states"):
        assert loc in result.preferred_locations
    for non_us in ("europe", "canada", "india", "uk"):
        assert non_us in result.exclude_locations

    # Core domains and verified must-have tech
    for domain in (
        "distributed-systems",
        "workflow-orchestration",
        "multi-tenant-postgres",
        "ai-llm-evals",
        "healthcare-ehr",
        "billing-fintech",
    ):
        assert domain in result.core_domains

    must_lower = {k.lower() for k in result.must_have_keywords}
    for kw in ("typescript", "go", "python", "postgresql", "temporal", "grpc"):
        assert kw in must_lower

    # Postgres targeting_filters payload contract
    policy = load_targeting(REPO_ROOT)
    payload = result.to_filter_payload(current_policy=policy)
    for col in (
        "name",
        "is_active",
        "include_titles",
        "exclude_titles",
        "preferred_locations",
        "exclude_locations",
        "allow_remote",
        "company_blocklist",
        "priority_companies",
        "must_have_keywords",
        "nice_to_have_keywords",
        "min_triage_score",
        "reapply_cooldown_days",
        "max_applications_per_day",
        "min_host_delay_seconds",
        "submit_default_mode",
        "source",
        "seed_role_text",
    ):
        assert col in payload
    assert payload["source"] == "resume_auto"


def test_distill_auto_blocks_arbitrary_current_employer_without_hardcoding() -> None:
    bank = _make_synthetic_bank()
    result = distill_filters_from_resume(bank)

    assert "acme robotics" in result.company_blocklist
    assert "ancient corp" not in result.company_blocklist
    assert "san francisco" in result.preferred_locations
    assert "austin" in result.preferred_locations
    assert "distributed-systems" in result.core_domains
    assert "Go" in result.must_have_keywords


def test_distill_with_seed_job_sharpens_titles_and_intersection_keywords() -> None:
    bank = load_experience_bank(REPO_ROOT)
    policy = load_targeting(REPO_ROOT)
    seed_jd = (
        "We are hiring a Staff Workflow Infrastructure Engineer in New York or Remote (US). "
        "You will design durable execution engines using Temporal, Go, gRPC, PostgreSQL, "
        "Kubernetes, and OpenTelemetry with high throughput and ClickHouse analytics."
    )

    result = distill_filters_from_resume(
        bank,
        seed_title="Staff Workflow Infrastructure Engineer (US Remote)",
        seed_job_text=seed_jd,
        current_policy=policy,
    )

    # Exact cleaned seed title and variants placed at front of include_titles
    assert result.include_titles[0] == "staff workflow infrastructure engineer"
    assert "senior workflow infrastructure engineer" in result.include_titles[:4]
    assert "workflow infrastructure engineer" in result.include_titles[:4]

    # Intersection keywords (in both seed JD and experience_bank) lead must_have_keywords
    top_must_lower = {k.lower() for k in result.must_have_keywords[:7]}
    for shared_kw in ("temporal", "go", "grpc", "postgresql", "kubernetes"):
        assert shared_kw in top_must_lower

    # Seed-only high-signal domain terms land in nice_to_have_keywords
    nice_lower = {k.lower() for k in result.nice_to_have_keywords}
    assert "durable execution" in nice_lower
    assert "opentelemetry" in nice_lower
    assert "clickhouse" in nice_lower

    # US city mentioned in seed JD is added to preferred_locations
    assert "new york" in result.preferred_locations
    assert "nyc" in result.preferred_locations
    assert "Staff Workflow Infrastructure Engineer" in result.rationale


def test_distill_seed_title_removes_conflicting_exclusion() -> None:
    bank = load_experience_bank(REPO_ROOT)
    result = distill_filters_from_resume(
        bank,
        seed_title="Forward Deployed Engineer",
        seed_job_text="Customer-facing TypeScript and Python systems integration role.",
    )

    assert "forward deployed engineer" in result.include_titles
    assert "forward deployed" not in result.exclude_titles


def test_extract_custom_board_jobs_json_ld() -> None:
    html = """
    <html>
      <head>
        <script type="application/ld+json">
        {
          "@context": "https://schema.org",
          "@graph": [
            {
              "@type": "Organization",
              "name": "ExampleCo"
            },
            {
              "@type": "JobPosting",
              "title": "Senior Distributed Systems Engineer",
              "url": "/careers/senior-distributed-systems",
              "jobLocationType": "TELECOMMUTE",
              "jobLocation": {
                "@type": "Place",
                "address": {
                  "@type": "PostalAddress",
                  "addressLocality": "San Francisco",
                  "addressRegion": "CA",
                  "addressCountry": "US"
                }
              }
            },
            {
              "@type": "JobPosting",
              "title": "Staff Infrastructure Engineer",
              "url": "https://example.com/careers/staff-infra",
              "jobLocation": [
                {
                  "@type": "Place",
                  "address": {
                    "@type": "PostalAddress",
                    "addressLocality": "New York",
                    "addressRegion": "NY"
                  }
                }
              ]
            },
            {
              "@type": "JobPosting",
              "title": "Senior Distributed Systems Engineer",
              "url": "/careers/senior-distributed-systems"
            }
          ]
        }
        </script>
      </head>
      <body><h1>Careers</h1></body>
    </html>
    """
    jobs = extract_custom_board_jobs("https://example.com/careers", html, "ExampleCo")

    assert len(jobs) == 2
    assert jobs[0] == {
        "title": "Senior Distributed Systems Engineer",
        "url": "https://example.com/careers/senior-distributed-systems",
        "location": "San Francisco, CA, US; Remote",
    }
    assert jobs[1] == {
        "title": "Staff Infrastructure Engineer",
        "url": "https://example.com/careers/staff-infra",
        "location": "New York, NY",
    }


def test_extract_custom_board_jobs_semantic_html_anchors() -> None:
    html = """
    <html>
      <body>
        <nav>
          <a href="/">Home</a>
          <a href="/careers">Careers</a>
          <a href="/about">About</a>
        </nav>
        <main>
          <section class="open-roles">
            <ul class="job-list">
              <li class="job-posting">
                <a href="/careers/backend-engineer-123">
                  <span class="job-title">Senior Backend Engineer</span>
                  <span class="job-location">San Francisco, CA / Remote</span>
                </a>
              </li>
              <li class="job-posting">
                <a href="https://jobs.ashbyhq.com/exampleco/abcd-1234">Staff AI Engineer</a>
                <span class="office-location">New York, NY</span>
              </li>
              <li class="job-posting">
                <a href="/careers/backend-engineer-123">Senior Backend Engineer</a>
              </li>
            </ul>
          </section>
          <div class="social">
            <a href="https://twitter.com/exampleco">Follow Engineering</a>
            <a href="https://linkedin.com/company/exampleco">LinkedIn</a>
          </div>
        </main>
        <footer>
          <a href="/careers/privacy-policy">Privacy Policy</a>
        </footer>
      </body>
    </html>
    """
    jobs = extract_custom_board_jobs("https://example.com/careers", html, "ExampleCo")

    assert len(jobs) == 2
    assert jobs[0] == {
        "title": "Senior Backend Engineer",
        "url": "https://example.com/careers/backend-engineer-123",
        "location": "San Francisco, CA / Remote",
    }
    assert jobs[1] == {
        "title": "Staff AI Engineer",
        "url": "https://jobs.ashbyhq.com/exampleco/abcd-1234",
        "location": "New York, NY",
    }


def test_extract_custom_board_jobs_ignores_marketing_only_page() -> None:
    html = """
    <html>
      <body>
        <nav><a href="/careers">Careers</a></nav>
        <main>
          <a href="/blog/engineering-culture">Read More</a>
          <a href="/about">About Us</a>
          <a href="mailto:jobs@example.com">Email Us</a>
        </main>
      </body>
    </html>
    """
    assert extract_custom_board_jobs("https://example.com/careers", html, "ExampleCo") == []
