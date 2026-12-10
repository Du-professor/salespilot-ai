from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

import httpx

from app.contracts.rag_workspace import EmbeddingModelDescriptor, RagModelUnavailable

from .config import RagSettings
from .local_embeddings import LocalTransformerEmbeddings
from .model_catalog import (
    model_availability,
    model_directory,
    models_directory,
    resolve_model_spec,
    write_manifest,
)

DEFAULT_MIRRORS: tuple[str, ...] = (
    "https://huggingface.co",
    "https://hf-mirror.com",
)

MODEL_FILES: dict[str, tuple[str, ...]] = {
    "bge-small-zh-v1.5": (
        "config.json",
        "model.safetensors",
        "special_tokens_map.json",
        "tokenizer.json",
        "tokenizer_config.json",
        "vocab.txt",
    ),
    "bge-m3": (
        "config.json",
        "model.safetensors",
        "sentencepiece.bpe.model",
        "special_tokens_map.json",
        "tokenizer.json",
        "tokenizer_config.json",
    ),
}


def _download_file(
    client: httpx.Client,
    *,
    urls: Sequence[str],
    dest: Path,
) -> None:
    part = dest.with_name(f"{dest.name}.part")
    errors: list[str] = []
    for url in urls:
        try:
            if part.exists():
                part.unlink()
            written = 0
            with client.stream("GET", url) as response:
                if response.status_code != 200:
                    errors.append(f"{url} -> HTTP {response.status_code}")
                    continue
                with part.open("wb") as handle:
                    for chunk in response.iter_bytes(chunk_size=1024 * 256):
                        if chunk:
                            handle.write(chunk)
                            written += len(chunk)
            if written <= 0:
                errors.append(f"{url} -> 0 bytes")
                if part.exists():
                    part.unlink()
                continue
            part.replace(dest)
            return
        except Exception as exc:
            errors.append(f"{url} -> {exc}")
            if part.exists():
                try:
                    part.unlink()
                except OSError:
                    pass
    raise RagModelUnavailable(
        f"下载本地模型文件 {dest.name} 失败：{'; '.join(errors)}",
        code="embedding_model_download_failed",
    )


def ensure_local_model(
    model_id: str = "bge-small-zh-v1.5",
    *,
    models_dir: Path | None = None,
    base_urls: Sequence[str] = DEFAULT_MIRRORS,
    verify_runtime: bool = True,
    transport: httpx.BaseTransport | None = None,
) -> EmbeddingModelDescriptor:
    """下载或校验固定版本本地嵌入模型，原子写入磁盘并生成 model_manifest.json。"""
    settings = RagSettings.from_environment()
    spec = resolve_model_spec(model_id, settings)
    if spec.provider == "workspace":
        return spec.descriptor()

    root = models_dir if models_dir is not None else models_directory(settings)
    directory = model_directory(spec, settings, root)
    required_files = MODEL_FILES.get(spec.model_id)
    if not required_files or not spec.repo_id:
        raise RagModelUnavailable(
            f"模型 {spec.model_id} 未登记下载文件清单。",
            code="embedding_model_unavailable",
            retryable=False,
        )

    ready, _, _ = model_availability(spec, settings, root)
    files_complete = all(
        (directory / name).is_file() and (directory / name).stat().st_size > 0
        for name in required_files
    )
    if ready and files_complete:
        if verify_runtime:
            return LocalTransformerEmbeddings(spec, settings, models_dir=root).check()
        return spec.descriptor()

    directory.mkdir(parents=True, exist_ok=True)
    mirrors = tuple(url.rstrip("/") for url in base_urls if url.strip()) or DEFAULT_MIRRORS
    timeout = httpx.Timeout(120.0, connect=20.0)
    with httpx.Client(follow_redirects=True, timeout=timeout, transport=transport) as client:
        for filename in required_files:
            dest = directory / filename
            if dest.is_file() and dest.stat().st_size > 0:
                continue
            urls = [f"{mirror}/{spec.repo_id}/resolve/{spec.revision}/{filename}" for mirror in mirrors]
            _download_file(client, urls=urls, dest=dest)

    write_manifest(spec, directory, files=list(required_files))
    if verify_runtime:
        return LocalTransformerEmbeddings(spec, settings, models_dir=root).check()
    return spec.descriptor()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="下载并校验 SalesPilot 本地嵌入模型")
    parser.add_argument("model_id", nargs="?", default="bge-small-zh-v1.5", help="模型 ID，例如 bge-small-zh-v1.5 或 bge-m3")
    parser.add_argument("--models-dir", type=Path, default=None, help="自定义本地模型根目录")
    parser.add_argument("--no-verify", action="store_true", help="仅下载并生成清单，跳过推理自检")
    args = parser.parse_args(argv)

    descriptor = ensure_local_model(
        args.model_id,
        models_dir=args.models_dir,
        verify_runtime=not args.no_verify,
    )
    print(f"OK {descriptor.model_id} ({descriptor.dimensions}d, rev={descriptor.revision})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
