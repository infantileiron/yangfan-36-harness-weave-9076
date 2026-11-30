import numpy as np

FEATURES = ("tension", "opening", "repeat")


class WeaveFeatures:
    def __init__(self, train):
        raw = self.raw(train)
        self.center = raw.mean(axis=0)
        self.scale = raw.std(axis=0)
        if (self.scale < 1e-6).any():
            raise ValueError("训练批在张力、开口和纹样周期上都需有非零变化。")

    @staticmethod
    def raw(rows):
        return np.array([[row[key] for key in FEATURES] for row in rows])

    def transform(self, rows, crossed):
        values = (self.raw(rows) - self.center) / self.scale
        if not crossed:
            return values
        tension, opening, repeat = values.T
        return np.column_stack((values, tension * opening, opening * repeat))
