"""AgentCard 签名合规检查（SCS-Card）：国密（SM2/SM3）扩展的策略校验器。

背景：A2A 规范允许 AgentCard 携带 ``signatures``（JWS，RFC 7515，protected header + signature）。
国内金融/政务场景要求商用密码（SM2 签名 / SM3 摘要）。本模块提供**策略与结构**层面的校验，
并支持注入真实密码学验签函数（如基于 gmssl 的实现）；未注入时只做结构/策略检查，
报告里明确标注 ``crypto_verified=False``，不会把结构合规冒充成验签通过。

注意：``SM2-SM3`` 作为 JWS ``alg`` 值**目前不是 IANA/JOSE 注册值**，是本项目的提案标识
（见 docs/standards/agentcard-sm2-extension.md）。
"""
from __future__ import annotations

import base64
import json
from typing import Any, Callable

# 通用国际算法（基线）与国密提案算法
INTERNATIONAL_ALGS = {"ES256", "ES384", "RS256", "PS256", "EdDSA"}
GUOMI_ALGS = {"SM2-SM3"}  # 提案值，非 IANA 注册
FORBIDDEN_ALGS = {"none", "HS256", "HS384", "HS512"}  # 公钥签名场景禁用 none/对称

Verifier = Callable[[bytes, bytes, dict], bool]  # (signing_input, signature, header) -> ok


def _b64url_decode(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def check_card_signatures(card: dict, *, require_guomi: bool = False,
                          verifier: Verifier | None = None) -> dict[str, Any]:
    """返回 {"value": 0-100|None, "details": {...}}。

    每条签名按 5 项检查等权计分：protected 可解码 / alg 合法 / 含 kid / 含 jku 或 x5c / 
    (若提供 verifier) 验签通过；未提供 verifier 时该项不计入分母。
    require_guomi=True 时，没有任何国密签名则整体扣为 0 并给出原因。
    """
    sigs = card.get("signatures") or []
    if not sigs:
        return {"value": None if not require_guomi else 0.0,
                "details": {"reason": "no signatures", "guomi_required": require_guomi}}
    passed = total = 0
    findings: list[dict] = []
    has_guomi = False
    for i, sig in enumerate(sigs):
        checks: dict[str, bool] = {}
        header: dict = {}
        try:
            header = json.loads(_b64url_decode(sig.get("protected", "")))
            checks["protected_decodable"] = isinstance(header, dict)
        except Exception:  # noqa: BLE001
            checks["protected_decodable"] = False
        alg = header.get("alg")
        checks["alg_allowed"] = alg in (INTERNATIONAL_ALGS | GUOMI_ALGS) and alg not in FORBIDDEN_ALGS
        checks["has_kid"] = bool(header.get("kid"))
        checks["has_key_ref"] = bool(header.get("jku") or header.get("x5c"))
        if alg in GUOMI_ALGS:
            has_guomi = True
        if verifier is not None and checks["protected_decodable"]:
            signing_input = f"{sig.get('protected', '')}.{card.get('_payload_b64', '')}".encode()
            try:
                checks["crypto_verified"] = bool(verifier(
                    signing_input, _b64url_decode(sig.get("signature", "")), header))
            except Exception:  # noqa: BLE001
                checks["crypto_verified"] = False
        passed += sum(checks.values())
        total += len(checks)
        findings.append({"index": i, "alg": alg, "checks": checks})
    value = passed / total * 100 if total else None
    reason = None
    if require_guomi and not has_guomi:
        value, reason = 0.0, "guomi signature required but none present"
    return {"value": None if value is None else round(value, 2), "details": {
        "signatures": len(sigs), "has_guomi": has_guomi, "guomi_required": require_guomi,
        "crypto_verified": verifier is not None, "reason": reason, "findings": findings}}
