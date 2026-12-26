"""Synthetic candidate-order stress test. Never calls an external model."""

from itertools import permutations
from hashlib import sha256

from contracts.models import CandidateEvidence, Chunk, EvidenceRef, VersionKey
from .selection import reorder


CASES = {
    "course": ("区块链课程负责学院的办公室在哪里？", "区块链课程由软件学院负责。",
               "软件学院办公室位于A楼。", "计算机学院办公室位于B楼。", "课程实验提交窗口为周日。"),
    "award": ("启明星奖学金设立方的总部在哪里？", "启明星奖学金由启明基金会设立。",
              "启明基金会总部位于北京。", "求是基金会总部位于上海。", "奖学金金额为200元。"),
    "competing": ("北辰项目合作公司的总部在哪里？", "北辰项目由南岭公司承接。",
                  "南岭公司总部位于武汉。", "东港项目由南湖公司承接。", "南湖公司总部位于天津。"),
    "alias": ("晨光奖学金设立方的办公地点在哪里？", "晨光奖学金由远山基金会设立。",
              "远山会（远山基金会简称）办公地点在西区。", "爱心基金会办公地点在东区。", "晨光奖学金申报条件已更新。"),
    "project": ("星河项目承接公司的总部在哪里？", "星河项目由山海公司承接。",
                "山海公司总部位于青岛。", "江海公司总部位于苏州。", "星河项目周三启动。"),
}


def candidate(i: int, text: str) -> CandidateEvidence:
    raw = text.encode()
    key = VersionKey(f"doc-{i}", 1)
    ref = EvidenceRef(f"{key.doc_id}:v1:b0-{len(raw)}", key, 0, len(raw), sha256(raw).hexdigest())
    return CandidateEvidence(Chunk(ref, text), float(5-i))


def measure():
    results = {}
    for case, (question, first, second, distractor, noise) in CASES.items():
        # Two distinct documents repeat the first fact. Either can support hop 1.
        orders = set(permutations([first, first, second, distractor, noise]))
        hits = dict(baseline=0, mmr=0, coverage=0)
        for order in orders:
            rows = [candidate(i, t) for i, t in enumerate(order)]
            for mode in hits:
                ranked = rows if mode == "baseline" else reorder(question, rows, mode)
                hits[mode] += {r.chunk.text for r in ranked[:2]} == {first, second}
        results[case] = {"orders": len(orders), **hits}
    return results


if __name__ == "__main__":
    import json
    print(json.dumps(measure(), indent=2))
