"""Install a nautilus-python MenuProvider for GNOME Files 43 and later."""

from .common import ACTION, EXTENSIONS, Adapter, Files, Paths


def files(paths: Paths) -> Files:
    extension = paths.data / "nautilus-python/extensions/rom_format_converter_menu.py"
    suffixes = tuple(f".{ext}" for ext in EXTENSIONS)
    # The extension runs in Nautilus' own Python interpreter. Keep Qt out of it.
    source = f"""import sys

from gi.repository import Gio, GLib, GObject, Nautilus

SUFFIXES = {suffixes!r}
LAUNCHER = {str(paths.launcher)!r}


def activate(item, paths):
    try:
        Gio.Subprocess.new([LAUNCHER, "gui", "--", *paths], Gio.SubprocessFlags.NONE)
    except GLib.Error as error:
        print("Could not start ROM Format Converter:", error, file=sys.stderr)


class RomFormatConverterMenu(GObject.GObject, Nautilus.MenuProvider):
    def get_file_items(self, files):
        paths = []
        for info in files:
            if info.is_directory() or info.get_uri_scheme() != "file":
                return []
            path = info.get_location().get_path()
            if not path or not path.lower().endswith(SUFFIXES):
                return []
            paths.append(path)
        if not paths:
            return []
        item = Nautilus.MenuItem(name="RomFormatConverter::Convert", label={ACTION!r})
        item.connect("activate", activate, paths)
        return [item]
"""
    return {extension: (source.encode(), 0o644)}


ADAPTER = Adapter(
    "nautilus",
    "Nautilus",
    ("nautilus",),
    files,
    notice="Nautilus 43+ requires nautilus-python. Quit Nautilus and reopen it.",
)
