"""自定义异常"""


class AppError(Exception):
    def __init__(self, code: int, message: str):
        self.code = code
        self.message = message
        super().__init__(message)


class FileTypeError(AppError):
    def __init__(self, message="不支持的文件类型，仅支持 PDF/Word"):
        super().__init__(415, message)


class FileTooLargeError(AppError):
    def __init__(self, message="文件大小超过 20MB 限制"):
        super().__init__(413, message)


class NotFoundError(AppError):
    def __init__(self, message="资源不存在"):
        super().__init__(404, message)


class AIServiceError(AppError):
    def __init__(self, message="AI 服务不可用，请检查 Ollama 是否运行"):
        super().__init__(503, message)
