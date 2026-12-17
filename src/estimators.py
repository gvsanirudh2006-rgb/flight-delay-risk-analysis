"""Model classes saved inside models/*.joblib.

Kept in their own module so a saved model always refers to
`src.estimators.LogitModel`, however training was started.
"""
import numpy as np
from scipy import sparse
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import OneHotEncoder, StandardScaler


class LogitModel:
    """Logistic regression on scaled numbers plus one-hot hour, weekday and airline."""

    def __init__(self, numeric):
        self.numeric = numeric
        self.scaler = StandardScaler()
        self.onehot = OneHotEncoder(handle_unknown="ignore")
        self.model = LogisticRegression(max_iter=500, C=1.0)

    def _x(self, df, fit=False):
        if fit:
            self.medians = df[self.numeric].astype(float).median()
        num = df[self.numeric].astype(float).fillna(self.medians)
        # past rates enter on the log-odds scale
        te = [c for c in self.numeric if c.startswith("te_")]
        num[te] = np.log(num[te].clip(1e-4, 1 - 1e-4) / (1 - num[te].clip(1e-4, 1 - 1e-4)))
        cat = df[["dep_hour", "weekday", "AIRLINE"]].astype(str)
        # sparse, so 4 million rows fit in memory
        if fit:
            return sparse.hstack([sparse.csr_matrix(self.scaler.fit_transform(num)), self.onehot.fit_transform(cat)]).tocsr()
        return sparse.hstack([sparse.csr_matrix(self.scaler.transform(num)), self.onehot.transform(cat)]).tocsr()

    def fit(self, df, y):
        self.model.fit(self._x(df, fit=True), y)
        return self

    def predict_proba(self, df):
        return self.model.predict_proba(self._x(df))[:, 1]
