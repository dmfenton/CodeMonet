from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_testflight_delegates_signing_to_platform_action() -> None:
    workflow = (ROOT / ".github/workflows/testflight.yml").read_text()
    fastfile = (ROOT / "ios/fastlane/Fastfile").read_text()

    # Public repo: the private platform action is used from a SHA-pinned checkout.
    assert workflow.count("uses: ./.platform-actions/.github/actions/isolated-ios-signing") == 2
    assert "dmfenton/platform/.github/actions" not in workflow
    assert "apple-actions/import-codesign-certs" not in workflow
    assert "security create-keychain" not in workflow
    assert 'ENV.fetch("FENTON_IOS_SIGNER_PATH")' in fastfile
    assert "skip_codesigning: true" in fastfile
    assert "skip_package_ipa: true" in fastfile


def test_testflight_signing_names_the_dedicated_ci_account() -> None:
    """The action refuses self-hosted signing unless told the account it runs as."""
    workflow = (ROOT / ".github/workflows/testflight.yml").read_text()

    assert "runs-on: [self-hosted, codemonet-ios, laptop, dedicated-signing]" in workflow
    assert workflow.count("expected-user: fenton-ci") == 1


def test_testflight_reads_signing_secrets_from_ssm_after_the_gate() -> None:
    """Signing secrets come from SSM with the Face ID-gated role, never repository secrets."""
    workflow = (ROOT / ".github/workflows/testflight.yml").read_text()
    build = workflow.split("\n  build-ios:\n", maxsplit=1)[1].split("\n  skip-report:\n")[0]

    assert "environment: codemonet-testflight-production" in build
    assert "id-token: write" in build
    gate = build.index("release_gate_client.py github-actions-codemonet-testflight")
    read = build.index("ssm-secrets/ssm_secrets.py")
    assert gate < read < build.index("- name: Acquire shared macOS CI lock")
    for name in (
        "APP_STORE_CONNECT_API_KEY_P8",
        "IOS_DISTRIBUTION_CERT_P12",
        "IOS_DISTRIBUTION_CERT_PASSWORD",
    ):
        assert f"secrets.{name}" not in workflow
