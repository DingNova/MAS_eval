import base64
import json

from mas_eval.validators.agentcard_sig import check_card_signatures


def _prot(**h):
    return base64.urlsafe_b64encode(json.dumps(h).encode()).decode().rstrip("=")


def test_no_sigs():
    assert check_card_signatures({})["value"] is None
    assert check_card_signatures({}, require_guomi=True)["value"] == 0.0


def test_guomi_ok_structure_only():
    card = {"signatures": [{"protected": _prot(alg="SM2-SM3", kid="k1", jku="https://x/jwks"),
                            "signature": "AAAA"}]}
    r = check_card_signatures(card, require_guomi=True)
    assert r["value"] == 100.0 and r["details"]["crypto_verified"] is False


def test_none_alg_rejected_and_guomi_missing():
    card = {"signatures": [{"protected": _prot(alg="none", kid="k"), "signature": ""}]}
    r = check_card_signatures(card, require_guomi=True)
    assert r["value"] == 0.0


def test_verifier_failure_lowers_score():
    card = {"signatures": [{"protected": _prot(alg="ES256", kid="k", jku="u"), "signature": "AAAA"}]}
    r = check_card_signatures(card, verifier=lambda *_: False)
    assert r["value"] == 80.0
