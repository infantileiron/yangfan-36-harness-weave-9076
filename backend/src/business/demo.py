from random import Random


def demo_rows():
    rng = Random(361129)
    rows = []
    for split, tag, count in (("训练","T",220),("校准","C",120),("留出","H",120),("待处理","P",7)):
        for idx in range(count):
            if tag == "P":
                tension, opening, repeat = [(10.5,4,14),(3,5,14),(10,4,12),(9.7,4.5,15),
                                            (3,21,21),(9,6,18),(4,8,8)][idx]
                fault = None
            else:
                tension, opening, repeat = rng.uniform(1,11), rng.uniform(3,22), rng.uniform(5,25)
                interaction = ((tension - 6) / 2.8) * ((12 - opening) / 5)
                logit = -1 + 2.8 * interaction + .25 * (repeat - 15) / 4
                from math import exp
                fault = int(rng.random() < 1 / (1 + exp(-logit)))
            loom = "ZS-1" if tag == "P" and idx < 4 else f"ZS-{idx % 3 + 1}"
            rows.append(dict(sample_id=f"ZS-{tag}{idx+1:02d}",split=split,loom=loom,
                             tension=tension,opening=opening,repeat=repeat,fault=fault))
    return rows
