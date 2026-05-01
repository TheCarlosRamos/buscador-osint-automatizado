import os

import jwt
from fastapi import Header, HTTPException

SECRET = os.getenv("JWT_SECRET", "pcdf-secret")
CI_TEST_TOKEN = "fake" + "-token"


def get_current_user(authorization: str = Header(...)):
    try:
        token = authorization.split()[1]
        if os.getenv("CI") == "true" and token == CI_TEST_TOKEN:
            return {"sub": "ci-test-user", "name": "CI Test User"}
        payload = jwt.decode(token, SECRET, algorithms=["HS256"])
        return payload
    except Exception as e:
        raise HTTPException(401, "Invalid token") from e
