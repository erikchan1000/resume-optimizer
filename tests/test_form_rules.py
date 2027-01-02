"""Unit tests for deterministic ATS form-safety & confirmation rules."""

from __future__ import annotations

import pytest

from jobswarm.form_rules import (
    classify_text_location_question,
    classify_work_auth_question,
    detect_unprofiled_or_legal_blocker,
    is_location_text_prompt,
    pick_eeo_option,
    pick_sponsorship_option,
    pick_us_citizen_option,
    pick_work_auth_option,
    select_job_locations,
    verify_ashby_confirmation,
)

BASE_ANSWERS = {
    "identity": {
        "city": "San Jose",
        "state": "California",
        "country": "United States",
        "postal_code": None,
    },
    "employment": {
        "earliest_start_date": None,
        "notice_period": "2 weeks",
    },
    "eeo_voluntary": {
        "gender": "Male",
        "race_ethnicity": "Asian",
        "veteran_status": "I am not a protected veteran",
        "disability_status": "No, I do not have a disability and have not had one in the past",
    },
}


class TestWorkAuthClassificationAndPolarity:
    """Covers Airbnb #6150, DoorDash #5037, Affirm #5976, and typo/combined edge cases."""

    @pytest.mark.parametrize(
        "label",
        [
            # Airbnb #6150
            "Will you now or in the future require company sponsorship to retain or extend your work authorization in the country where the job is located?*",
            # DoorDash #5037 (both current and future)
            "Will you now require immigration sponsorship by our company to attain or maintain your employment eligibility (e.g., H-1B, E-3, TN, O-1, STEM OPT, or any immigration work authorization requiring a written submission from the company to a government agency)?*",
            "Will you in the future require immigration sponsorship by our company to attain or maintain your employment eligibility (e.g., H-1B, E-3, TN, O-1, STEM OPT, or any immigration work authorization requiring a written submission from the company to a government agency)? *",
            # Affirm #5976
            "Do you require immigration sponsorship to work for Affirm in the United States?*",
            "Will you require immigration sponsorship at any point in the future to maintain authorization to work in the United States?*",
            # Standard variations & typos from brief
            "Will you now or in the future require sponsorship for employment visa status (e.g., H-1B visa status)?",
            "Do you now or in the future require sponsorship for work authorization?",
            "Will you require immigration sponsorship for employment eligibility?",
            "Do you need sponorship or an OPT or H4 visa?",
            "Will you require Stripe to sponsor you for a work permit now or in the future for the location(s) you selected in in your previous response? *",
            "Will you require employer sponsorship for a visa or work authorization, either now or in the future?",
        ],
    )
    def test_sponsorship_questions_take_priority(self, label: str) -> None:
        assert classify_work_auth_question(label) == "sponsorship"

    @pytest.mark.parametrize(
        "label",
        [
            "Are you legally authorized to work in the US without sponsorship?",
            "Are you legally authorized to work in the United States without requiring visa sponsorship now or in the future?",
            "Are you legally authorized to work in the United States without the need for current or future visa sponsorship?*",
            "Are you legally authorized to work in the country for this position without requiring employer-sponsored work authorization?*",
            "Are you eligible to work in the US without company sponsorship?",
            "Are you legally authorized to work in the US and will not require sponsorship?",
        ],
    )
    def test_combined_auth_and_sponsorship(self, label: str) -> None:
        assert classify_work_auth_question(label) == "combined_auth_and_sponsorship"

    @pytest.mark.parametrize(
        "label",
        [
            "Are you legally authorized to work in the country where the job is located? *",
            "Are you legally authorized to work in the United States?*",
            "Are you legally authorised to work full-time in the country where this job is based?*",
            "Are you legally work authorized to work in the US?*",
            "Are you currently authorized to work in the U.S.?*",
            "Will you be legally authorized to work in the country in which you will be based for this role by your anticipated employment start date?",
            # Real receipt regressions: incidental 'visa' / 'immigration' inside work-auth prompts
            "Are you currently legally authorized to work in the country in which this job is based (e.g. you are a citizen, you have a visa, etc.)?*",
            "Are you currently authorized to work in the United States, either as a U.S. citizen, permanent resident, or on a transferable TN visa?",
            "Are you presently authorized under U.S. immigration laws to work in the United States?*",
            "What is your current legal working status in the United States?",
        ],
    )
    def test_pure_work_authorization(self, label: str) -> None:
        assert classify_work_auth_question(label) == "work_authorization"

    @pytest.mark.parametrize(
        "label",
        [
            "Are you a U.S. Citizen? *",
            "US Citizen?",
            "Citizenship Status",
            "Nationality",
            "ITAR Requirements",
            "EXPORT COMPLIANCE*",
            "For export-control purposes, do you meet the definition of a U.S. person under the International Traffic in Arms Regulations (ITAR)?",
            "This role requires U.S. citizenship or lawful permanent resident status due to CJIS requirements. Do you meet this requirement?*",
            "This role involves working on FedRamp. To access FedRamp authorized systems, US citizenship is required. Do you meet this qualification?",
            # Real receipt regressions: helper notes mentioning 'visa' / 'sponsorship' MUST NOT invert U.S. Person to sponsorship
            "Are you a U.S. Person (U.S. Citizen, National, Lawful Permanent Resident, Refugee, or Asylee), and can you provide documentation establishing U.S. Person status upon hire? Please note: Candidates who require visa sponsorship (e.g. H-1B, F-1, O-1, L-1, etc.) are not U.S. Persons.*",
            "We have a requirement for US personhood (a US citizen, a US national, or a Green Card holder). Do you meet that requirement? (Please note: Visa holders do not meet this requirement and should select “No.”)*",
        ],
    )
    def test_us_citizenship_and_export_control(self, label: str) -> None:
        assert classify_work_auth_question(label) == "us_citizenship"

    @pytest.mark.parametrize(
        "label",
        [
            "Is your most recent country of citizenship one of the following countries: Cuba, Iran, North Korea (DPRK), or Syria?*",
            "OFAC: Please indicate whether you are either a citizen or lawful permanent resident of any of the following countries: Cuba, Crimea, Iran, North Korea, Russia, Syria or Sudan.*",
            "Asana is seeking the below information for the exclusive and limited purpose of complying with U.S. export control laws... Are you a citizen or legal permanent resident of Cuba, Iran, North Korea, Syria or Ukraine (Crimea region)?*",
        ],
    )
    def test_ofac_sanctioned_country_citizenship_isolated(self, label: str) -> None:
        assert classify_work_auth_question(label) == "sanctioned_country_citizenship"

    def test_relativity_sponsorship_with_itar_note_stays_sponsorship(self) -> None:
        label = (
            "Will you now or in the future require employment visa sponsorship "
            "(e.g., H-1B, H-4, TN, OPT, CPT etc.)? **If you are currently on OPT, CPT, "
            "H-4 Visa you do NOT qualify as a U.S Person status as defined by ITAR***"
        )
        assert classify_work_auth_question(label) == "sponsorship"

    def test_deemed_export_affect_is_not_us_citizenship(self) -> None:
        label = "Does the deemed export rule affect your employment by Everpure?*"
        assert classify_work_auth_question(label) == "other"

    def test_pick_us_citizen_option(self) -> None:
        assert pick_us_citizen_option(["Yes", "No"], us_citizen=True) == "Yes"
        assert (
            pick_us_citizen_option(
                [
                    "Yes, I am a US person (a US citizen, a US national, or a Green Card holder).",
                    "No, I am not a US person (not a US citizen, not a US national, and not a Green Card holder).",
                ],
                us_citizen=True,
            )
            == "Yes, I am a US person (a US citizen, a US national, or a Green Card holder)."
        )
        assert (
            pick_us_citizen_option(
                [
                    "Lawful Permanent Resident (Green Card)",
                    "A United States citizen or national",
                    "Foreign national requiring export license",
                ],
                us_citizen=True,
            )
            == "A United States citizen or national"
        )
        assert (
            pick_us_citizen_option(
                [
                    "I am a U.S. person – this includes any individual who is a citizen of the United States...",
                    "I am not a U.S. person",
                ],
                us_citizen=True,
            )
            == "I am a U.S. person – this includes any individual who is a citizen of the United States..."
        )
        assert pick_us_citizen_option(["Yes", "No"], us_citizen=False) == "No"

    def test_pick_work_auth_prefers_us_citizen_and_rejects_miris_require_support(self) -> None:
        assert (
            pick_work_auth_option(
                ["Authorized to work (OPT/CPT)", "Permanent Resident", "US Citizen"],
                authorized_in_us=True,
            )
            == "US Citizen"
        )
        assert (
            pick_sponsorship_option(
                [
                    "No, I require support now",
                    "No visa required (e.g. US Citizen, Green Card holder)",
                ],
                requires_sponsorship=False,
            )
            == "No visa required (e.g. US Citizen, Green Card holder)"
        )
        assert (
            pick_sponsorship_option(
                ["No, I require support now"],
                requires_sponsorship=False,
            )
            is None
        )

    def test_pick_sponsorship_false_never_selects_yes(self) -> None:
        airbnb_options = [
            "Yes, I will require immigration sponsorship now to legally work in the country where the job is located.",
            "Yes, I will require immigration sponsorship in the future.",
            "No, I will not require immigration sponsorship now or in the future.",
        ]
        assert (
            pick_sponsorship_option(airbnb_options, requires_sponsorship=False)
            == "No, I will not require immigration sponsorship now or in the future."
        )
        assert pick_sponsorship_option(["Yes", "No"], requires_sponsorship=False) == "No"
        assert (
            pick_sponsorship_option(
                ["Yes, I require sponsorship", "Yes, I will require sponsorship in the future"],
                requires_sponsorship=False,
            )
            is None
        )
        assert (
            pick_sponsorship_option(
                ["I do not require sponsorship", "I require sponsorship"],
                requires_sponsorship=False,
            )
            == "I do not require sponsorship"
        )
        assert (
            pick_sponsorship_option(
                ["No sponsorship required", "Requires sponsorship"],
                requires_sponsorship=False,
            )
            == "No sponsorship required"
        )
        assert (
            pick_sponsorship_option(
                [
                    "No, I do not require sponsorship now, but I will require sponsorship in the future",
                    "No, I do not require sponsorship now and will not require sponsorship in the future",
                ],
                requires_sponsorship=False,
            )
            == "No, I do not require sponsorship now and will not require sponsorship in the future"
        )
        assert (
            pick_work_auth_option(
                ["Yes, with sponsorship", "Yes, without sponsorship", "No"],
                authorized_in_us=True,
            )
            == "Yes, without sponsorship"
        )

    def test_pick_sponsorship_true_selects_affirmative_only(self) -> None:
        options = [
            "No, I will not require sponsorship",
            "Yes, I will require immigration sponsorship now.",
        ]
        assert (
            pick_sponsorship_option(options, requires_sponsorship=True)
            == "Yes, I will require immigration sponsorship now."
        )
        assert pick_sponsorship_option(["No", "Never"], requires_sponsorship=True) is None

    def test_pick_work_auth_option_rejects_sponsorship_required(self) -> None:
        opts = [
            "Yes, I require sponsorship",
            "Yes, I am authorized to work without sponsorship",
            "No",
        ]
        assert (
            pick_work_auth_option(opts, authorized_in_us=True)
            == "Yes, I am authorized to work without sponsorship"
        )
        assert (
            pick_work_auth_option(
                ["Yes, no restriction.", "No, I am not authorized."],
                authorized_in_us=True,
            )
            == "Yes, no restriction."
        )
        assert (
            pick_work_auth_option(
                ["Yes, I will require sponsorship"],
                authorized_in_us=True,
            )
            is None
        )
        assert (
            pick_work_auth_option(["Yes", "No"], authorized_in_us=False) == "No"
        )


class TestLocationTextClassification:
    """Covers Stripe #328 and Affirm #5976."""

    def test_stripe_328_city_and_state_is_not_boolean(self) -> None:
        label = "If located in the US, in what city and state do you reside?*"
        assert classify_text_location_question(label) == "city_state"
        assert is_location_text_prompt(label) is True

    @pytest.mark.parametrize(
        ("label", "expected"),
        [
            ("Where are you currently located?", "city_state"),
            ("Where do you reside?", "city_state"),
            ("In what city do you live?", "city"),
            ("Which U.S. State or Canadian Province do you reside in?*", "state"),
            ("Please select the country where you currently reside. *", "country"),
            ("Country of Residence", "country"),
            ("What is your postal code?", "postal_code"),
            ("ZIP / Postal Code", "postal_code"),
            ("Are you located in the United States?", "none"),
            ("Are you authorized to work in the country where this job is based?*", "none"),
            ("Passport Country", "none"),
        ],
    )
    def test_classifications(self, label: str, expected: str) -> None:
        assert classify_text_location_question(label) == expected

    def test_boolean_located_in_us_not_blocked_as_text_prompt(self) -> None:
        assert is_location_text_prompt("Are you located in the United States?") is False
        assert is_location_text_prompt("Street address line 1") is True
        assert is_location_text_prompt("What is your preferred office location?*") is True


class TestSelectJobLocations:
    """Covers Datadog #10547 and relocation/preference ordering."""

    def test_datadog_10547_excludes_san_francisco(self) -> None:
        options = ["San Francisco", "Boston", "New York", "Seattle", "Austin"]
        job_location = "Boston, Massachusetts, USA; New York, New York, USA"
        selected = select_job_locations(options, job_location, candidate_city="San Jose", willing_to_relocate=True)
        assert selected == ["Boston", "New York"]
        assert "San Francisco" not in selected

    def test_datadog_10547_without_relocation_returns_empty(self) -> None:
        options = ["San Francisco", "Boston", "New York"]
        job_location = "Boston, Massachusetts, USA; New York, New York, USA"
        assert (
            select_job_locations(options, job_location, candidate_city="San Jose", willing_to_relocate=False)
            == []
        )

    def test_prefers_bay_area_and_remote_over_distant_hubs(self) -> None:
        options = ["New York", "Menlo Park, CA", "Seattle", "Boston"]
        assert (
            select_job_locations(options, "Menlo Park, CA; New York, NY", willing_to_relocate=True)
            == ["Menlo Park, CA"]
        )
        assert (
            select_job_locations(["New York", "Remote (US)", "Chicago"], "Remote - US", willing_to_relocate=False)
            == ["Remote (US)"]
        )

    def test_bay_area_phrase_matches_bay_area_cities(self) -> None:
        options = ["New York", "San Francisco", "San Jose"]
        selected = select_job_locations(options, "San Francisco Bay Area", candidate_city="San Jose")
        assert selected == ["San Jose", "San Francisco"]

    def test_short_aliases_respect_word_boundaries(self) -> None:
        options = ["Atlanta", "Dallas", "Podcast Studio", "Los Angeles", "Washington, D.C."]
        assert select_job_locations(options, "LA; DC", willing_to_relocate=True) == [
            "Los Angeles",
            "Washington, D.C.",
        ]

    def test_empty_or_unmatched_returns_empty(self) -> None:
        assert select_job_locations(["San Francisco", "New York"], "") == []
        assert select_job_locations(["San Francisco", "New York"], "London, UK") == []


class TestPickEeoOption:
    """Covers Reddit #13970 and Robinhood #2643."""

    def test_reddit_13970_unprofiled_decline_only(self) -> None:
        sex_orient = ["Heterosexual", "Gay or Lesbian", "Bisexual", "Not listed", "Prefer not to answer"]
        assert pick_eeo_option("unprofiled", sex_orient, BASE_ANSWERS["eeo_voluntary"]) == "Prefer not to answer"

        transgender = ["Yes", "No", "Not listed"]
        assert pick_eeo_option("unprofiled", transgender, BASE_ANSWERS["eeo_voluntary"]) is None

        pronouns = ["He/him/his", "She/her/hers", "They/them/theirs"]
        assert pick_eeo_option("unprofiled", pronouns, BASE_ANSWERS["eeo_voluntary"]) is None

    def test_robinhood_2643_veteran_rejects_non_protected_veteran(self) -> None:
        opts_with_clean = [
            "I am a protected veteran",
            "I identify as a non-protected veteran",
            "I am not a protected veteran",
            "I don't wish to answer",
        ]
        assert (
            pick_eeo_option("veteran_status", opts_with_clean, BASE_ANSWERS["eeo_voluntary"])
            == "I am not a protected veteran"
        )

        opts_without_clean = [
            "I am a protected veteran",
            "I identify as a non-protected veteran",
            "I don't wish to answer",
        ]
        assert (
            pick_eeo_option("veteran_status", opts_without_clean, BASE_ANSWERS["eeo_voluntary"])
            == "I don't wish to answer"
        )

        opts_only_ambiguous = [
            "I am a protected veteran",
            "I identify as a non-protected veteran",
        ]
        assert pick_eeo_option("veteran_status", opts_only_ambiguous, BASE_ANSWERS["eeo_voluntary"]) is None

    def test_gender_race_and_disability(self) -> None:
        assert pick_eeo_option("gender", ["Female", "Male", "Decline"], BASE_ANSWERS["eeo_voluntary"]) == "Male"
        assert pick_eeo_option("gender", ["Woman", "Man", "Prefer not to say"], BASE_ANSWERS["eeo_voluntary"]) == "Man"
        assert (
            pick_eeo_option("race_ethnicity", ["White", "Asian: East Asian", "Decline"], BASE_ANSWERS["eeo_voluntary"])
            == "Asian: East Asian"
        )
        assert (
            pick_eeo_option("race_ethnicity", ["White", "East Asian", "Decline"], BASE_ANSWERS["eeo_voluntary"])
            == "East Asian"
        )
        assert (
            pick_eeo_option(
                "disability_status",
                ["Yes, I have a disability", "No, I don't have a disability", "I don't wish to answer"],
                BASE_ANSWERS["eeo_voluntary"],
            )
            == "No, I don't have a disability"
        )

    def test_unknown_field_kind_raises(self) -> None:
        with pytest.raises(ValueError, match="unexpected EEO field_kind"):
            pick_eeo_option("sexual_orientation", ["Prefer not to answer"], {})  # type: ignore[arg-type]


class TestUnprofiledAndLegalBlockers:
    """Covers OpenAI #3784, Robinhood #2643, Supabase #15618, and privacy notices."""

    def test_openai_3784_start_date_and_arbitration(self) -> None:
        assert (
            detect_unprofiled_or_legal_blocker("When can you start a new role?", True, BASE_ANSWERS)
            is not None
        )
        assert (
            detect_unprofiled_or_legal_blocker("Earliest start date", False, BASE_ANSWERS)
            is not None
        )
        assert (
            detect_unprofiled_or_legal_blocker("Applicant Arbitration Agreement Acknowledgement", True, BASE_ANSWERS)
            is not None
        )
        with_date = {
            **BASE_ANSWERS,
            "employment": {"earliest_start_date": "2027-02-01"},
        }
        assert detect_unprofiled_or_legal_blocker("When can you start a new role?", True, with_date) is None

    def test_work_auth_mentioning_start_date_is_not_blocked(self) -> None:
        label = "Will you be legally authorized to work in the country in which you will be based for this role by your anticipated employment start date?"
        assert detect_unprofiled_or_legal_blocker(label, True, BASE_ANSWERS) is None

    def test_robinhood_2643_finra_oba_and_gov_official(self) -> None:
        oba = "Do you have: b) any Outside Business Activities that you wish to continue?"
        gov = "Do you currently hold or have you held, within the last 5 years, a position as a government official?"
        assert detect_unprofiled_or_legal_blocker(oba, True, BASE_ANSWERS) is not None
        assert detect_unprofiled_or_legal_blocker("Are you registered with a FINRA broker-dealer?", True, BASE_ANSWERS) is not None
        assert detect_unprofiled_or_legal_blocker(gov, True, BASE_ANSWERS) is not None
        assert (
            detect_unprofiled_or_legal_blocker(
                "Are you currently subject to any non-compete agreement?",
                True,
                BASE_ANSWERS,
            )
            is not None
        )

    def test_supabase_15618_passport_country_vs_residence(self) -> None:
        assert detect_unprofiled_or_legal_blocker("Passport Country", True, BASE_ANSWERS) is not None
        assert detect_unprofiled_or_legal_blocker("Country of citizenship", False, BASE_ANSWERS) is not None
        assert detect_unprofiled_or_legal_blocker("Country of Residence", True, BASE_ANSWERS) is None

    def test_postal_code_only_blocks_when_required(self) -> None:
        assert detect_unprofiled_or_legal_blocker("Postal code", True, BASE_ANSWERS) is not None
        assert detect_unprofiled_or_legal_blocker("Postal code", False, BASE_ANSWERS) is None

    def test_privacy_and_gdpr_notices_are_not_blockers(self) -> None:
        assert detect_unprofiled_or_legal_blocker("Airbnb Candidate Privacy Policy*", True, BASE_ANSWERS) is None
        assert (
            detect_unprofiled_or_legal_blocker(
                "I understand my application will be processed in accordance with Datadog’s Candidate Privacy Policy.*",
                True,
                BASE_ANSWERS,
            )
            is None
        )
        assert (
            detect_unprofiled_or_legal_blocker(
                "By checking this box, I consent to Reddit collecting, storing, and processing my responses to the demographic data surveys above.*",
                True,
                BASE_ANSWERS,
            )
            is None
        )


class TestVerifyAshbyConfirmation:
    """Covers Supabase #15618 / #15578 / #15558 false-positive confirmations."""

    def test_supabase_15618_spinner_active_fails(self) -> None:
        ok, reason = verify_ashby_confirmation(
            {
                "url": "https://jobs.ashbyhq.com/supabase/0055f731/application",
                "has_active_spinner": True,
                "has_submit_button_visible": True,
                "form_still_present": True,
                "validation_errors": [],
                "confirmation_container_text": "Thank you for applying",
                "heading_texts": ["Application submitted"],
            }
        )
        assert ok is False
        assert "spinner" in reason.lower()

    def test_validation_errors_fail(self) -> None:
        ok, reason = verify_ashby_confirmation(
            {
                "url": "https://jobs.ashbyhq.com/supabase/0055f731/application",
                "has_active_spinner": False,
                "has_submit_button_visible": False,
                "form_still_present": False,
                "validation_errors": ["This field is required"],
                "confirmation_container_text": "Application submitted",
                "heading_texts": [],
            }
        )
        assert ok is False
        assert "validation" in reason.lower()

    def test_form_and_submit_visible_rejects_jd_text(self) -> None:
        ok, reason = verify_ashby_confirmation(
            {
                "url": "https://jobs.ashbyhq.com/supabase/0055f731/application",
                "has_active_spinner": False,
                "has_submit_button_visible": True,
                "form_still_present": True,
                "validation_errors": [],
                "confirmation_container_text": "Thank you for applying to Supabase!",
                "heading_texts": ["Application"],
            }
        )
        assert ok is False
        assert "submit" in reason.lower()

    def test_valid_confirmation_container_passes(self) -> None:
        ok, matched = verify_ashby_confirmation(
            {
                "url": "https://jobs.ashbyhq.com/openai/9d11e1d8/application",
                "has_active_spinner": False,
                "has_submit_button_visible": False,
                "form_still_present": False,
                "validation_errors": [],
                "confirmation_container_text": "Your application has been submitted. We have received your application.",
                "heading_texts": ["Success"],
            }
        )
        assert ok is True
        assert "submitted" in matched.lower()

    def test_valid_confirmation_heading_passes_when_submit_hidden(self) -> None:
        ok, matched = verify_ashby_confirmation(
            {
                "url": "https://jobs.ashbyhq.com/artie/123/application",
                "has_active_spinner": False,
                "has_submit_button_visible": False,
                "form_still_present": True,
                "validation_errors": [],
                "confirmation_container_text": "",
                "heading_texts": ["Thank you for applying!"],
            }
        )
        assert ok is True
        assert matched == "Thank you for applying!"

    def test_missing_confirmation_text_fails(self) -> None:
        ok, reason = verify_ashby_confirmation(
            {
                "url": "https://jobs.ashbyhq.com/supabase/0055f731/application",
                "has_active_spinner": False,
                "has_submit_button_visible": False,
                "form_still_present": False,
                "validation_errors": [],
                "confirmation_container_text": "",
                "heading_texts": ["Software Engineer - AI Tooling"],
            }
        )
        assert ok is False
        assert "no dedicated confirmation" in reason.lower()


def test_history_start_date_year_and_month_not_blocked() -> None:
    answers = {
        "identity": {"postal_code": None},
        "employment": {"earliest_start_date": None},
    }
    assert detect_unprofiled_or_legal_blocker("Start date year", False, answers) is None
    assert detect_unprofiled_or_legal_blocker("Start date month", False, answers) is None
    assert detect_unprofiled_or_legal_blocker("End date year", False, answers) is None


def test_work_auth_accuracy_attestation_is_other() -> None:
    label = (
        "I understand that Peloton relies on my answers about work authorization "
        "and sponsorship. If any answer is inaccurate or incomplete, Peloton may "
        "stop considering my application, withdraw any offer, or end my employment.*"
    )
    assert classify_work_auth_question(label) == "other"


def test_configured_legal_disclosures_unblock_non_compete_and_arbitration() -> None:
    answers = {
        "identity": {"postal_code": None},
        "employment": {"earliest_start_date": None},
        "legal": {
            "non_compete": False,
            "arbitration_agreement": True,
            "finra_oba": None,
            "government_official": None,
        },
    }
    assert (
        detect_unprofiled_or_legal_blocker(
            "Are you currently subject to any non-compete or non-solicitation agreement?",
            True,
            answers,
        )
        is None
    )
    assert (
        detect_unprofiled_or_legal_blocker(
            "Please review and acknowledge Roblox's Candidate Arbitration Agreement*",
            True,
            answers,
        )
        is None
    )
    assert (
        detect_unprofiled_or_legal_blocker(
            "Do you have any FINRA outside business activities?",
            True,
            answers,
        )
        is not None
    )
    answers_with_passport = {
        **answers,
        "identity": {"postal_code": None, "passport_country": "United States"},
    }
    assert detect_unprofiled_or_legal_blocker("Passport Country*", True, answers) is not None
    assert (
        detect_unprofiled_or_legal_blocker("Passport Country*", True, answers_with_passport)
        is None
    )


def test_relocation_before_start_date_not_blocked_and_ashby_custom_success_banner() -> None:
    answers = {
        "identity": {"postal_code": None},
        "employment": {"earliest_start_date": None},
    }
    firecrawl_q = (
        "This role is on-site 3+ days a week at SF HQ or the Toronto Hub. "
        "Are you currently based in the Bay Area or Greater Toronto Area, "
        "or willing to relocate to one of them before your start date? (Required to be considered.)"
    )
    assert detect_unprofiled_or_legal_blocker(firecrawl_q, True, answers) is None

    ok, matched = verify_ashby_confirmation(
        {
            "url": "https://jobs.ashbyhq.com/writer/abc/application",
            "has_active_spinner": False,
            "has_submit_button_visible": False,
            "form_still_present": False,
            "validation_errors": [],
            "confirmation_container_text": "Success Thanks, got it! You'll hear from us soon.",
            "heading_texts": ["Software engineer, generative AI", "Success"],
        }
    )
    assert ok is True
    assert "Thanks, got it!" in matched


class TestAuditRegressions:
    """Regressions from auditor-selectors (#3) and auditor-unmapped (#5)."""

    @pytest.mark.parametrize(
        "label",
        [
            "Are you a U.S. person or protected individual as defined by 8 U.S.C. 1324b(a)(3) under the Immigration and Nationality Act?",
            "Under the Immigration and Naturalization Act, are you a protected individual for export compliance?",
            "Are you a protected individual under U.S. export control laws (8 U.S.C. 1324b)?",
        ],
    )
    def test_protected_individual_and_ina_classify_as_us_citizenship(self, label: str) -> None:
        assert classify_work_auth_question(label) == "us_citizenship"

    def test_export_control_with_work_auth_and_requires_does_not_flip_to_sponsorship(self) -> None:
        label = (
            "U.S. export control laws require us to verify your current immigration "
            "and work authorization status."
        )
        assert classify_work_auth_question(label) == "work_authorization"

    @pytest.mark.parametrize(
        "label",
        [
            "Do you require work authorization to work in the United States?",
            "Will you now or in the future require work authorization?",
            "To keep your US work authorization over the next 12 months, would an employer need to do any of the following?",
            "Would we need to file a visa petition on your behalf?",
        ],
    )
    def test_require_work_auth_and_employer_need_classify_as_sponsorship(self, label: str) -> None:
        assert classify_work_auth_question(label) == "sponsorship"

    def test_seekr_citizen_of_the_us(self) -> None:
        assert (
            pick_us_citizen_option(
                ["Citizen of the U.S.", "Lawful Permanent Resident", "Not a citizen of the U.S."],
                us_citizen=True,
            )
            == "Citizen of the U.S."
        )
        assert (
            pick_us_citizen_option(
                ["Citizen of the U.S.", "Not a citizen of the U.S."],
                us_citizen=False,
            )
            == "Not a citizen of the U.S."
        )

    def test_first_resonance_sponsorship_polarity_under_work_auth_label(self) -> None:
        opts = [
            "Yes, I will require sponsorship now or in the future",
            "No, I will not require sponsorship",
        ]
        assert classify_work_auth_question("Work Authorization") == "work_authorization"
        assert (
            pick_work_auth_option(opts, authorized_in_us=True)
            == "No, I will not require sponsorship"
        )
        assert (
            pick_work_auth_option(opts, authorized_in_us=False)
            == "Yes, I will require sponsorship now or in the future"
        )
        assert (
            pick_work_auth_option(
                ["Yes, I require sponsorship", "No, I am not authorized to work"],
                authorized_in_us=True,
            )
            is None
        )

    def test_rox_vitalize_within_quizlet_wing_dedalus_pickers(self) -> None:
        # Rox-Data-Corp
        assert (
            pick_sponsorship_option(
                [
                    "Transfer or extend a visa within the next 12 months",
                    "No, nothing within the next 12 months",
                ],
                requires_sponsorship=False,
            )
            == "No, nothing within the next 12 months"
        )
        # Vitalize
        assert (
            pick_work_auth_option(
                [
                    "Can work for any employer",
                    "Can work for my current employer",
                    "Seeking work authorization",
                ],
                authorized_in_us=True,
            )
            == "Can work for any employer"
        )
        # within.ai
        assert (
            pick_sponsorship_option(
                [
                    "I have an H-1B and will require transfer",
                    "I am a US Citizen / Green Card Holder",
                ],
                requires_sponsorship=False,
            )
            == "I am a US Citizen / Green Card Holder"
        )
        # Quizlet & Wing
        assert (
            pick_sponsorship_option(
                ["H-1B", "F-1 OPT", "Not applicable"],
                requires_sponsorship=False,
            )
            == "Not applicable"
        )
        assert (
            pick_sponsorship_option(["H-1B", "TN", "N/A"], requires_sponsorship=False)
            == "N/A"
        )
        # Dedalus Labs (order-independent local preference)
        dedalus_opts = [
            "Based in SF — visa sponsorship required",
            "Not currently in SF, but willing to relocate — no visa sponsorship required",
            "Not currently in SF, but willing to relocate — visa sponsorship required",
            "Based in SF — no visa sponsorship required",
        ]
        assert (
            pick_work_auth_option(dedalus_opts, authorized_in_us=True)
            == "Based in SF — no visa sponsorship required"
        )

    def test_agility_hybrid_parenthetical_and_bay_area_cities(self) -> None:
        options = ["Fremont, CA", "Salem, OR", "Pittsburgh, PA", "New York, NY"]
        job_loc = "Hybrid- Any Office (Fremont, CA, Salem, OR, or Pittsburgh, PA)"
        assert select_job_locations(options, job_loc, candidate_city="San Jose") == [
            "Fremont, CA"
        ]
        assert select_job_locations(
            ["Salem, OR", "Pittsburgh, PA", "New York, NY"],
            job_loc,
            candidate_city="San Jose",
            willing_to_relocate=True,
        ) == ["Salem, OR", "Pittsburgh, PA"]
        assert select_job_locations(
            ["Sunnyvale, CA", "New York, NY"],
            "Hybrid- Sunnyvale, CA",
            candidate_city="San Jose",
        ) == ["Sunnyvale, CA"]
        # Ensure parenthetical state names never pollute non-local roles
        assert select_job_locations(
            ["San Francisco, CA", "Los Angeles, CA"],
            "Los Angeles, California, USA",
            candidate_city="San Jose",
            willing_to_relocate=True,
        ) == ["Los Angeles, CA"]

    @pytest.mark.parametrize(
        "banner",
        [
            "Your application has been successfully submitted.",
            "Thank you for submitting your application!",
            "Your application has been received.",
        ],
    )
    def test_ashby_confirmation_new_phrases(self, banner: str) -> None:
        ok, matched = verify_ashby_confirmation(
            {
                "url": "https://jobs.ashbyhq.com/agave/abc/application",
                "has_active_spinner": False,
                "has_submit_button_visible": False,
                "form_still_present": False,
                "validation_errors": [],
                "confirmation_container_text": banner,
                "heading_texts": ["Success"],
            }
        )
        assert ok is True
        assert matched == banner

    def test_veeam_concurrent_business_oba_blocker(self) -> None:
        label = "Do you currently own, operate, or provide services to any other business?"
        blocker = detect_unprofiled_or_legal_blocker(label, True, BASE_ANSWERS)
        assert blocker is not None
        assert "FINRA" in blocker or "outside business" in blocker.lower()
