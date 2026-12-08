# AI SLOP VERSION - DO NOT DEPLOY
# Generated from one prompt: "write a python function that makes random test sets
# from a question bank using a table of specifications" and accepted without review.
# Kept only for the ELEC4 "AI slop vs engineered" comparison (section 9).
import random


def generate_test(items, tos, num_sets=3, seed=None, recent_ids=None):
    # make the test
    total = tos["total_items"]
    sets = []
    for s in range(num_sets):
        qs = random.sample(items, total)   # pick random questions
        test = []
        for i, q in enumerate(qs):
            choices = list(q.get("choices", []))
            random.shuffle(choices)          # shuffle choices
            test.append({
                "no": i + 1,
                "item_id": q["id"],
                "choices": choices,
                "answer": "ABCDEF"[q.get("answer_index", 0)],  # answer letter
            })
        sets.append(test)
    return sets
