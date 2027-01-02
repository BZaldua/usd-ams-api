from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from src.preview.renderer import BlenderPreviewRenderer


def test_blender_preview_renderer_invokes_cli_and_encodes_gif(
    tmp_path: Path, monkeypatch
):
    master_usd = tmp_path / "mesa_master_v001.usda"
    master_usd.write_text("#usda 1.0\n", encoding="utf-8")
    output_gif = tmp_path / "mesa_master_v001_preview.gif"

    monkeypatch.setattr(
        "src.preview.renderer.shutil.which",
        lambda exe: "/usr/bin/blender" if exe == "blender" else "/usr/bin/ffmpeg",
    )

    captured_cmds = []

    def fake_run(cmd, capture_output=True, text=True, timeout=180, check=False):
        captured_cmds.append(cmd)
        if cmd[0] == "/usr/bin/blender":
            out_dir = Path(cmd[cmd.index("--output-dir") + 1])
            for idx in range(1, 4):
                (out_dir / f"frame_{idx:04d}.png").write_bytes(b"fake-png")
        elif cmd[0] == "/usr/bin/ffmpeg":
            output_gif.write_bytes(b"GIF89a-fake")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("src.preview.renderer.subprocess.run", fake_run)

    renderer = BlenderPreviewRenderer(
        blender_executable="blender",
        frames=3,
        resolution_x=256,
        resolution_y=256,
        fps=12,
    )
    # Force ffmpeg path if Pillow is absent in minimal test envs
    monkeypatch.setattr(
        renderer,
        "_assemble_gif_with_pillow",
        MagicMock(side_effect=ImportError("No Pillow")),
    )

    result_path = renderer.render_turntable(str(master_usd), str(output_gif))
    assert result_path == str(output_gif)
    assert output_gif.exists()
    assert captured_cmds[0][0] == "/usr/bin/blender"
    assert "--background" in captured_cmds[0]
    assert "--usd-path" in captured_cmds[0]


def test_blender_preview_renderer_raises_when_binary_missing(
    tmp_path: Path, monkeypatch
):
    master_usd = tmp_path / "missing_bin.usda"
    master_usd.write_text("#usda 1.0\n", encoding="utf-8")

    monkeypatch.setattr("src.preview.renderer.shutil.which", lambda _: None)
    renderer = BlenderPreviewRenderer(blender_executable="nonexistent-blender")

    with pytest.raises(RuntimeError, match="not found"):
        renderer.render_turntable(str(master_usd), str(tmp_path / "out.gif"))


def test_blender_proxy_generator_invokes_cli(tmp_path: Path, monkeypatch):
    from src.preview.proxy_generator import BlenderProxyGenerator

    input_usd = tmp_path / "hero_model.usda"
    input_usd.write_text("#usda 1.0\n", encoding="utf-8")
    output_proxy = tmp_path / "hero_model_proxy.usdc"

    monkeypatch.setattr(
        "src.preview.proxy_generator.shutil.which",
        lambda exe: "/usr/bin/blender" if exe == "blender" else None,
    )
    captured_cmds = []

    def fake_run(cmd, capture_output=True, text=True, timeout=180, check=False):
        captured_cmds.append(cmd)
        output_proxy.write_bytes(b"PXR-USDC-proxy")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("src.preview.proxy_generator.subprocess.run", fake_run)

    generator = BlenderProxyGenerator(blender_executable="blender", decimate_ratio=0.15)
    result = generator.generate_proxy(str(input_usd), str(output_proxy))
    assert result == str(output_proxy)
    assert output_proxy.exists()
    cmd = captured_cmds[0]
    assert cmd[0] == "/usr/bin/blender"
    assert "--background" in cmd
    assert "--input-usd" in cmd
    assert "--output-usd" in cmd
    assert "--ratio" in cmd
    assert cmd[cmd.index("--ratio") + 1] == "0.1500"


def test_blender_proxy_generator_raises_when_binary_missing(
    tmp_path: Path, monkeypatch
):
    from src.preview.proxy_generator import BlenderProxyGenerator

    input_usd = tmp_path / "missing_bin.usda"
    input_usd.write_text("#usda 1.0\n", encoding="utf-8")

    monkeypatch.setattr("src.preview.proxy_generator.shutil.which", lambda _: None)
    generator = BlenderProxyGenerator(blender_executable="nonexistent-blender")

    with pytest.raises(RuntimeError, match="not found"):
        generator.generate_proxy(str(input_usd), str(tmp_path / "out_proxy.usdc"))
