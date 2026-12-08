# -*- coding: utf-8 -*-
"""内核需要用户人工处理的环节（滑块 / 人脸 / 诚信签名）。"""


class NeedManual(Exception):
    """打码/人脸等无法自动完成的环节。"""

    def __init__(self, kind, message, data=None):
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.data = data or {}
