from typing import Any


class MineruClient:
    def parse(self, file_path: str, content_type: str) -> dict[str, Any]:
        return {"text": f"# MinERU解析结果\n\n来源文件：{file_path}\n类型：{content_type}"}
