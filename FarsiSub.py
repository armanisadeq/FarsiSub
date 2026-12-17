"""FarsiSub Edit menu entry."""
import runpy

def launch_farsisub():
    app = globals().get("resolve")
    if not app:
        import DaVinciResolveScript
        app = DaVinciResolveScript.scriptapp("Resolve")
    plugin = runpy.run_path(PLUGIN_PATH, init_globals={'WORKER_PYTHON': PYTHON_PATH})
    plugin['main'](app)

launch_farsisub()
