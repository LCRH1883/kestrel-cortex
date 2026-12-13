"""Optional PDF inference worker. No Django, vault access or network."""

import contextlib
import hashlib
import json
import sys
from importlib.metadata import version
from pathlib import Path

MODELS = {
    "layout": (
        ("docling-project/docling-layout-heron-101", "2e4993cf6bb211112084a2f80938f26138008917", {
            "config.json": "8cf34c2562f519819fe83dd3a0e53502c447161dd73c8956ce59323b201b350d",
            "preprocessor_config.json": "cd38cd59999e7a95d68e487fbe5132df3d4e5c32a0836add57e6126ba0c4eaf1",
            "model.safetensors": "c11fe1df2087f29c77359834ac34700a5d9a41516b3387a3df0d7c3d52440c4e",
        }),
        ("docling-project/docling-models", "2199320848bb9a8a519d22e4b528185a4f9a6f64", {
            "model_artifacts/tableformer/fast/tm_config.json": "dca6762508dddfae6d57d6cb4ef822c6000119dff0f3b6489db7413118c2622a",
            "model_artifacts/tableformer/fast/tableformer_fast.safetensors":
                "3119563aab5a7c96fda4d621119b63fd8806272b86c30936d15507616422f718",
        }),
    ),
    "ocr": (
        ("PaddlePaddle/PP-OCRv5_mobile_det", "0d63e78e2b680928f6b1747d76a08db6e645efb7", {
            "inference.json": "05feef1acb00aa4cd7362b15f7f501fc4f99d7b1fa73c1c871e0c7b1504b0f5c",
            "inference.pdiparams": "afa1820cb16c1fd0dad589d0f8b389139061c1ef6d68019685fd07be997dda5b",
            "inference.yml": "98069072e1b6b37d727fd9d9f11725faa46d6ea0de012f2ed26caea011c37699",
        }),
        ("PaddlePaddle/korean_PP-OCRv5_mobile_rec", "c02ecaf1f22bfd1c618cce154fd19185b47e663a", {
            "inference.json": "562404e3c590c50c93778d5f0a94df21b47b5ab8f3ea6d47c7f8a7930c3bc844",
            "inference.pdiparams": "cac3e5f12cf04aaa77f6a5bc704e4e736ef2908476551891d84b41b4e9090462",
            "inference.yml": "f757fa1c40e99edcf27e9cce879b93eb2a51fa46f5ef39095689b8c37dd75998",
        }),
    ),
}
PACKAGES = {
    "layout": {"docling": "2.158.0"},
    "ocr": {"paddleocr": "3.8.0", "paddlepaddle": "3.3.1", "pypdfium2": "5.15.2"},
}
MAX_INPUT = 20 * 1024 * 1024
MAX_OUTPUT = 1024 * 1024


def model_directory(root, repo):
    return root / repo.replace("/", "--")


def verified(path, checksum):
    if not path.is_file() or path.is_symlink():
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == checksum


def provenance(engine):
    return {**PACKAGES[engine], **{repo: revision for repo, revision, _ in MODELS[engine]}}


def _verify_pack(engine, root):
    if any(version(name) != expected for name, expected in PACKAGES[engine].items()):
        raise ValueError("Unexpected worker package version")
    for repo, _, files in MODELS[engine]:
        for name, checksum in files.items():
            if not verified(model_directory(root, repo) / name, checksum):
                raise ValueError("Model artifacts are not verified")


def _layout(source, root):
    from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
    from docling.datamodel.base_models import ConversionStatus, InputFormat
    from docling.datamodel.layout_model_specs import DOCLING_LAYOUT_HERON_101
    from docling.datamodel.pipeline_options import LayoutOptions, PdfPipelineOptions, TableFormerMode, TableStructureOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption
    from docling_core.types.doc import TableItem

    options = PdfPipelineOptions(
        artifacts_path=root, do_ocr=False, enable_remote_services=False, allow_external_plugins=False,
        accelerator_options=AcceleratorOptions(num_threads=2, device=AcceleratorDevice.CPU),
        layout_options=LayoutOptions(model_spec=DOCLING_LAYOUT_HERON_101),
        table_structure_options=TableStructureOptions(mode=TableFormerMode.FAST),
    )
    converter = DocumentConverter(allowed_formats=[InputFormat.PDF],
                                  format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)})
    result = converter.convert(source, max_num_pages=1, max_file_size=MAX_INPUT)
    if result.status != ConversionStatus.SUCCESS or set(result.document.pages) != {1}:
        raise ValueError("Layout worker could not read one page")
    document = result.document
    size = document.pages[1].size

    def box(bbox):
        b = bbox.to_top_left_origin(size.height)
        return [b.l / size.width, b.t / size.height, b.r / size.width, b.b / size.height]

    regions = []
    for item, _ in document.iterate_items():
        for loc in item.prov:
            region = {"label": item.label.value, "box": box(loc.bbox)}
            if isinstance(item, TableItem):
                region["cells"] = [
                    {"box": box(cell.bbox), "row": cell.start_row_offset_idx, "column": cell.start_col_offset_idx,
                     "row_span": cell.row_span, "column_span": cell.col_span}
                    for cell in item.data.table_cells if cell.bbox is not None
                ]
            regions.append(region)
    return {"width": size.width, "height": size.height, "regions": regions}


def _ocr(source, root):
    import pypdfium2 as pdfium
    from paddleocr import PaddleOCR

    image = Path("page.png")
    with pdfium.PdfDocument(source) as document:
        if len(document) != 1:
            raise ValueError("Expected one page")
        page = document[0]
        width, height = page.get_size()
        scale = min(3.0, 2600 / max(width, height))
        bitmap = page.render(scale=scale)
        pixel_width, pixel_height = bitmap.width, bitmap.height
        bitmap.to_pil().save(image)
        bitmap.close()
        page.close()
    detector, recognizer = [model_directory(root, repo) for repo, _, _ in MODELS["ocr"]]
    pipeline = PaddleOCR(
        text_detection_model_name=detector.name.split("--", 1)[1], text_detection_model_dir=str(detector),
        text_recognition_model_name=recognizer.name.split("--", 1)[1], text_recognition_model_dir=str(recognizer),
        use_doc_orientation_classify=False, use_doc_unwarping=False, use_textline_orientation=False,
        device="cpu", cpu_threads=2, enable_mkldnn=False,
    )
    result, = pipeline.predict(str(image), text_rec_score_thresh=0.0)
    return {"width": width, "height": height, "lines": [
        {"text": text, "confidence": float(score), "polygon": [
            [float(x) / pixel_width, float(y) / pixel_height] for x, y in polygon
        ]}
        for text, score, polygon in zip(result["rec_texts"], result["rec_scores"], result["rec_polys"], strict=True)
    ]}


def main(engine, model_root):
    import resource

    resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_INPUT, MAX_INPUT))
    resource.setrlimit(resource.RLIMIT_CPU, (90, 90))
    with contextlib.redirect_stdout(sys.stderr):
        _verify_pack(engine, model_root)
        contents = sys.stdin.buffer.read(MAX_INPUT + 1)
        if not contents.startswith(b"%PDF-") or len(contents) > MAX_INPUT:
            raise ValueError("Invalid page input")
        source = Path("page.pdf")
        source.write_bytes(contents)
        output = (_layout if engine == "layout" else _ocr)(source, model_root)
    encoded = json.dumps(output, allow_nan=False, ensure_ascii=False).encode()
    if len(encoded) > MAX_OUTPUT:
        raise ValueError("Model response exceeds size limit")
    sys.stdout.buffer.write(encoded)


if __name__ == "__main__":
    main(sys.argv[1], Path(sys.argv[2]))
