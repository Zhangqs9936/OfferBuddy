"""Explicit AI engineering review of the 50 already-inspected development labels."""
from pathlib import Path
import argparse

from evaluation.common import digest, read, write_new


CHANGES = {
    "c002": (2, "消息队列与扫表是已声明异步建单机制的关键替代设计比较，不要求两个方案都已实现；与c034同级。"),
    "c011": (2, "限时支付与超时释放已声明；订单定时处理测试可以直接验证状态转换，与c026保持一致，不因测试/开发措辞降级。"),
    "c025": (0, "只有高并发锁、超卖、幂等、限流的目录片段，没有可回答问题；不能靠关键词堆叠判直接相关。"),
    "c049": (2, "针对项目明确采用MQ的选型与故障经验提问，能直接检验异步创建订单的关键取舍；不要求题干重复全部业务细节。"),
}


def run(root):
    root = Path(root)
    packet = read(root / "retrieval-dev-pilot-v1/packets/project-01-business.json")
    original = read(root / "labels-dev-pilot-v1/project-01-business.json")
    assert len(packet["candidates"]) == len(original["labels"]) == 50
    assert original["packet_hash"] == digest(packet)
    labels = []
    for row in original["labels"]:
        grade, reason = CHANGES.get(row["candidate_id"], (row["grade"], row["reason"]))
        labels.append({"candidate_id": row["candidate_id"], "grade": grade, "reason": reason,
            "original_grade": row["grade"], "ai_review": "explicitly inspected against frozen protocol"})
    write_new(root / "development-review-v2/project-01-business.json", {
        "query_id": packet["query_id"], "packet_hash": digest(packet), "annotation": "ai_engineering_reviewed",
        "human_reviewed": False, "reviewer": "current AI engineering assistant", "labels": labels, "errors": [],
        "grade_changes": len(CHANGES), "reviewed_candidates": 50,
        "limits": ["AI review, not human gold", "Development pilot scores were already observed; no test labels used"]})
    return {"reviewed": 50, "changed": len(CHANGES), "human_reviewed": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", required=True)
    print(run(parser.parse_args().root))
