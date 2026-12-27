from fastapi import HTTPException
from openai import APIError, APITimeoutError, RateLimitError


def ask_failure(error):
    if isinstance(error, APITimeoutError):
        return HTTPException(504, '问答模型响应超时，请稍后再试。')
    if isinstance(error, RateLimitError):
        return HTTPException(503, '问答模型繁忙，请稍后再试。')
    if isinstance(error, APIError):
        return HTTPException(502, '问答模型服务暂时不可用，请稍后再试。')
    if isinstance(error, RuntimeError):
        return HTTPException(503, '问答服务暂不可用，请联系管理员检查配置。')
    return None
