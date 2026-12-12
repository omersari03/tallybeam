"""Standard-library entry point: report startup failures even before Qt loads."""

import os
import sys
import traceback
from paths import data_root


def main(argv=None):
    try:
        from app import main as run_desktop

        argv = sys.argv[1:] if argv is None else argv
        if argv:
            if len(argv) != 2 or argv[0] != "--trace":
                raise ValueError("Geçersiz başlatma seçeneği.")
            from trace_links import parse_link

            return run_desktop(trace=parse_link(argv[1]))
        return run_desktop()
    except Exception:
        detail = traceback.format_exc()
        folder = data_root()
        log = folder / "last_error.txt"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            log.write_text(detail, encoding="utf-8")
            message = (
                "Uygulama açılırken bir hata oluştu.\nAyrıntılar kaydedildi:\n"
                + str(log)
                + "\n\nKurulum bileşenleri eksikse TallyBeam kurucusunu tekrar çalıştırın."
            )
        except OSError:
            message = "Uygulama açılamadı ve hata günlüğü yazılamadı.\n" + detail[-1800:]
        if os.name == "nt":
            import ctypes

            ctypes.windll.user32.MessageBoxW(None, message, "TallyBeam", 0x10)
        else:
            print(detail, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
