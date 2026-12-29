import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Protocol

from config.settings import settings

_BLENDER_SCRIPT_PATH = Path(__file__).resolve().parent / "blender_script.py"


class PreviewRendererProtocol(Protocol):
    """Interface decoupling master preview generation from specific DCC/render engines."""

    def render_turntable(self, master_usd_path: str, output_gif_path: str) -> str:
        """Render a looping turntable GIF from a local master USD assembly."""
        ...


class BlenderPreviewRenderer(PreviewRendererProtocol):
    """Headless Blender CLI renderer generating looping turntable GIF previews."""

    def __init__(
        self,
        blender_executable: str | None = None,
        render_engine: str | None = None,
        resolution_x: int | None = None,
        resolution_y: int | None = None,
        frames: int | None = None,
        fps: int | None = None,
        timeout_seconds: int | None = None,
    ) -> None:
        self.blender_executable = blender_executable or settings.BLENDER_EXECUTABLE
        self.render_engine = render_engine or settings.BLENDER_RENDER_ENGINE
        self.resolution_x = resolution_x or settings.PREVIEW_RESOLUTION_X
        self.resolution_y = resolution_y or settings.PREVIEW_RESOLUTION_Y
        self.frames = frames or settings.PREVIEW_TURNTABLE_FRAMES
        self.fps = fps or settings.PREVIEW_TURNTABLE_FPS
        self.timeout_seconds = timeout_seconds or settings.BLENDER_TIMEOUT_SECONDS

    def render_turntable(self, master_usd_path: str, output_gif_path: str) -> str:
        """Execute Blender headless over master_usd_path and assemble frames into a GIF."""
        blender_bin = self._resolve_blender_binary()
        if not Path(master_usd_path).exists():
            raise FileNotFoundError(
                f"Master USD file not found for preview rendering: '{master_usd_path}'."
            )

        with tempfile.TemporaryDirectory() as frames_dir:
            cmd = self._build_blender_command(
                blender_bin, master_usd_path, frames_dir
            )
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
                check=False,
            )
            if result.returncode != 0:
                raise RuntimeError(
                    f"Blender preview render failed (exit={result.returncode}): "
                    f"{result.stderr.strip() or result.stdout.strip()}"
                )

            frame_paths = sorted(Path(frames_dir).glob("frame_*.png"))
            if not frame_paths:
                raise RuntimeError(
                    f"Blender completed without producing preview frames in '{frames_dir}'."
                )

            self._assemble_gif(frame_paths, Path(output_gif_path))
            return output_gif_path

    def render_still(self, usd_path: str, output_png_path: str) -> str:
        """Render a single deterministic hero-angle PNG frame from a local USD file."""
        blender_bin = self._resolve_blender_binary()
        if not Path(usd_path).exists():
            raise FileNotFoundError(
                f"USD file not found for still rendering: '{usd_path}'."
            )

        with tempfile.TemporaryDirectory() as frames_dir:
            cmd = self._build_blender_command(
                blender_bin, usd_path, frames_dir, frames=1
            )
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
                check=False,
            )
            if result.returncode != 0:
                raise RuntimeError(
                    f"Blender still render failed (exit={result.returncode}): "
                    f"{result.stderr.strip() or result.stdout.strip()}"
                )

            frame_paths = sorted(Path(frames_dir).glob("frame_*.png"))
            if not frame_paths:
                raise RuntimeError(
                    f"Blender completed without producing still frames in '{frames_dir}'."
                )

            dest_path = Path(output_png_path)
            dest_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(frame_paths[0], dest_path)
            return str(dest_path)

    def _resolve_blender_binary(self) -> str:
        resolved = shutil.which(self.blender_executable)
        if resolved:
            return resolved
        candidate = Path(self.blender_executable)
        if candidate.is_file():
            return str(candidate)
        raise RuntimeError(
            f"Blender executable '{self.blender_executable}' not found on PATH."
        )

    def _build_blender_command(
        self,
        blender_bin: str,
        master_usd_path: str,
        frames_dir: str,
        frames: int | None = None,
    ) -> list[str]:
        return [
            blender_bin,
            "--background",
            "--factory-startup",
            "--python-exit-code",
            "1",
            "--python",
            str(_BLENDER_SCRIPT_PATH),
            "--",
            "--usd-path",
            master_usd_path,
            "--output-dir",
            frames_dir,
            "--frames",
            str(frames if frames is not None else self.frames),
            "--res-x",
            str(self.resolution_x),
            "--res-y",
            str(self.resolution_y),
            "--engine",
            self.render_engine,
        ]

    def _assemble_gif(self, frame_paths: list[Path], output_gif_path: Path) -> None:
        output_gif_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._assemble_gif_with_pillow(frame_paths, output_gif_path)
            return
        except ImportError:
            pass

        ffmpeg_bin = shutil.which("ffmpeg")
        if ffmpeg_bin:
            self._assemble_gif_with_ffmpeg(
                ffmpeg_bin, frame_paths[0].parent, output_gif_path
            )
            return

        raise RuntimeError(
            "Neither Pillow nor ffmpeg is available to encode turntable GIF frames."
        )

    def _assemble_gif_with_pillow(
        self, frame_paths: list[Path], output_gif_path: Path
    ) -> None:
        from PIL import Image

        duration_ms = max(int(1000 / max(self.fps, 1)), 20)
        images = [Image.open(path).convert("RGB") for path in frame_paths]
        try:
            images[0].save(
                output_gif_path,
                save_all=True,
                append_images=images[1:],
                duration=duration_ms,
                loop=0,
                optimize=True,
            )
        finally:
            for img in images:
                img.close()

    def _assemble_gif_with_ffmpeg(
        self, ffmpeg_bin: str, frames_dir: Path, output_gif_path: Path
    ) -> None:
        input_pattern = str(frames_dir / "frame_%04d.png")
        vf_filter = (
            f"fps={self.fps},split[s0][s1];"
            "[s0]palettegen=stats_mode=diff[p];"
            "[s1][p]paletteuse=dither=bayer"
        )
        cmd = [
            ffmpeg_bin,
            "-y",
            "-framerate",
            str(self.fps),
            "-i",
            input_pattern,
            "-vf",
            vf_filter,
            "-loop",
            "0",
            str(output_gif_path),
        ]
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=self.timeout_seconds,
            check=False,
        )
        if result.returncode != 0:
            raise RuntimeError(
                f"ffmpeg GIF encoding failed (exit={result.returncode}): {result.stderr.strip()}"
            )
