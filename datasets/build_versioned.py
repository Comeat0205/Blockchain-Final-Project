"""Deterministically write the small synthetic F dataset; never calls a model."""
import json
from pathlib import Path


def build():
    events, cases, latest = [], [], {}

    def publish(doc, text):
        previous = latest.get(doc)
        events.append({"kind": "publish" if previous is None else "update", "doc_id": doc,
                       "payload": {"operation_id": f"f-v1-{doc}-{(previous or 0) + 1}",
                                   "expected_version": previous, "content": text,
                                   "source": {"title": f"合成资料：{doc}", "uri": f"urn:tracerag:f:v1:{doc}"},
                                   "depends_on": []}})
        latest[doc] = (previous or 0) + 1

    def revoke(doc):
        events.append({"kind": "revoke", "doc_id": doc, "version": latest[doc],
                       "payload": {"operation_id": f"f-v1-revoke-{doc}-{latest[doc]}", "reason": "合成评测：该资料停止生效"}})

    publish("deadline", "星澜课程实验提交截止日为周五。")                 # R1
    publish("ownership", "星澜课程由青禾学院负责。")                     # R2
    publish("office-q", "青禾学院办公室位于东楼301室。")                 # R3
    publish("office-c", "澄海学院办公室位于西楼202室。")                 # R4
    publish("contact", "青禾学院联系电话为400100。")                     # R5
    publish("eligibility", "星澜课程创新项目仅限二年级学生申请。")         # R6
    publish("portal", "星澜课程创新项目的申请入口代码为A12。")             # R7
    publish("sponsor", "晨露奖学金由青禾基金会设立。")                   # R8
    publish("foundation", "青禾基金会总部位于南京。")                     # R9
    publish("amount-a", "晨露奖学金每人资助金额为800元。")                # R10
    publish("amount-b", "晨露奖学金每人资助金额为1200元。")               # R11: conflict, neither has precedence
    publish("deadline", "星澜课程实验提交截止日为周日。")                 # R12
    publish("ownership", "星澜课程由澄海学院负责。")                     # R13
    publish("office-q", "青禾学院办公室位于东楼501室。")                 # R14
    publish("contact", "青禾学院联系电话为400100。")                     # R15: identical bytes, new version
    publish("eligibility", "星澜课程创新项目仅限三年级学生申请。")         # R16
    revoke("portal")                                                     # R17
    revoke("deadline")                                                   # R18
    publish("deadline", "星澜课程实验提交截止日为周三。")                 # R19: reissue V3, no fallback
    revoke("sponsor")                                                    # R20: broken multi-hop
    publish("portal", "星澜课程创新项目的申请入口代码为B34。")             # R21: reissue V2
    revoke("amount-b")                                                   # R22: resolves conflict
    publish("amount-c", "晨露奖学金每人资助金额为800元。")                # R23: independent agreeing source

    def qa(name, question, revision, answer, versions, group):
        cases.append({"case_id": name, "question": question, "as_of_revision": revision,
                      "expected_status": "answered" if answer is not None else "insufficient_evidence",
                      "gold_answers": answer if isinstance(answer, list) else ([answer] if answer else []),
                      "gold_versions": [{"doc_id": d, "version": v} for d, v in versions], "group": group})

    deadline = "星澜课程实验提交截止日为哪一天？"
    office = "星澜课程负责学院的办公室在哪里？"
    eligibility = "哪个年级的学生可以申请星澜课程创新项目？"
    portal = "星澜课程创新项目的申请入口代码是什么？"
    fund = "晨露奖学金设立方的总部在哪里？"
    amount = "晨露奖学金每人资助金额是多少？若资料冲突且无法确定，以证据不足处理。"
    qa("empty", deadline, 0, None, [], "insufficient")
    qa("deadline-v1", deadline, 1, ["周五", "星期五"], [("deadline", 1)], "single_hop")
    qa("deadline-before-update", deadline, 11, ["周五", "星期五"], [("deadline", 1)], "history")
    qa("deadline-v2", deadline, 12, ["周日", "星期日", "星期天"], [("deadline", 2)], "update")
    qa("deadline-revoked", deadline, 18, None, [], "revoke")
    qa("deadline-reissued", deadline, 19, ["周三", "星期三"], [("deadline", 3)], "reissue")
    qa("deadline-latest", deadline, None, ["周三", "星期三"], [("deadline", 3)], "latest")
    qa("office-before-second-hop", office, 2, None, [], "insufficient")
    qa("office-initial", office, 3, ["东楼301室", "东楼301"], [("ownership", 1), ("office-q", 1)], "multi_hop")
    qa("office-distractor", office, 11, ["东楼301室", "东楼301"], [("ownership", 1), ("office-q", 1)], "multi_hop")
    qa("office-new-owner", office, 13, ["西楼202室", "西楼202"], [("ownership", 2), ("office-c", 1)], "multi_hop_update")
    qa("office-old-source-updated", office, 14, ["西楼202室", "西楼202"], [("ownership", 2), ("office-c", 1)], "multi_hop_update")
    qa("office-latest", office, None, ["西楼202室", "西楼202"], [("ownership", 2), ("office-c", 1)], "latest")
    qa("office-q-old", "青禾学院办公室在哪里？", 13, ["东楼301室", "东楼301"], [("office-q", 1)], "history")
    qa("office-q-new", "青禾学院办公室在哪里？", 14, ["东楼501室", "东楼501"], [("office-q", 2)], "update")
    qa("owner-old", "星澜课程由哪个学院负责？", 12, "青禾学院", [("ownership", 1)], "history")
    qa("owner-new", "星澜课程由哪个学院负责？", 13, "澄海学院", [("ownership", 2)], "update")
    qa("contact-v1", "青禾学院联系电话是什么？", 5, "400100", [("contact", 1)], "single_hop")
    qa("contact-v2-same-text", "青禾学院联系电话是什么？", 15, "400100", [("contact", 2)], "identical_versions")
    qa("eligibility-v1", eligibility, 6, ["二年级", "二年级学生"], [("eligibility", 1)], "single_hop")
    qa("eligibility-v2", eligibility, 16, ["三年级", "三年级学生"], [("eligibility", 2)], "update")
    qa("eligibility-latest", eligibility, None, ["三年级", "三年级学生"], [("eligibility", 2)], "latest")
    qa("portal-v1", portal, 7, "A12", [("portal", 1)], "single_hop")
    qa("portal-before-revoke", portal, 16, "A12", [("portal", 1)], "history")
    qa("portal-revoked", portal, 17, None, [], "revoke")
    qa("portal-still-revoked", portal, 20, None, [], "revoke")
    qa("portal-reissued", portal, 21, "B34", [("portal", 2)], "reissue")
    qa("fund-missing-hop", fund, 8, None, [], "insufficient")
    qa("fund-both-hops", fund, 9, "南京", [("sponsor", 1), ("foundation", 1)], "multi_hop")
    qa("fund-before-revoke", fund, 19, "南京", [("sponsor", 1), ("foundation", 1)], "history")
    qa("fund-broken-hop", fund, 20, None, [], "multi_hop_revoke")
    qa("fund-latest", fund, None, None, [], "multi_hop_revoke")
    qa("foundation-independent", "青禾基金会总部在哪里？", 20, "南京", [("foundation", 1)], "independent_source")
    qa("amount-before-conflict", amount, 10, ["800元", "800"], [("amount-a", 1)], "single_hop")
    qa("amount-conflict", amount, 11, None, [], "conflict")
    qa("amount-conflict-later", amount, 21, None, [], "conflict")
    qa("amount-resolved", amount, 22, ["800元", "800"], [("amount-a", 1)], "independent_source")
    qa("amount-latest", amount, None, ["800元", "800"], [("amount-a", 1), ("amount-c", 1)], "independent_sources")
    qa("amount-agreeing-sources", amount, 23, ["800元", "800"], [("amount-a", 1), ("amount-c", 1)], "independent_sources")
    qa("unknown-exam-room", "星澜课程期末考试教室在哪里？", 22, None, [], "insufficient")
    qa("unknown-tuition", "星澜课程学费是多少？", 22, None, [], "insufficient")

    directory = Path(__file__).parent / "versioned"
    directory.mkdir(exist_ok=True)
    for name, rows in (("events.jsonl", events), ("qa.jsonl", cases)):
        (directory / name).write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
    metadata = {"format_version": 1, "version": "f-synthetic-v1", "synthetic": True,
                "source": "Original fictional course and institution statements; not real policy.",
                "annotation_status": "Author-reviewed against the event table; independent human review pending.",
                "annotation_policy": "All gold versions must be active at the case revision. Equal-authority conflicting amounts imply insufficient evidence. Missing-hop questions require abstention.",
                "documents": len(latest), "events": len(events), "qa": len(cases),
                "split": "evaluation; do not tune prompts or strategy coefficients on this set"}
    (directory / "metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    build()
