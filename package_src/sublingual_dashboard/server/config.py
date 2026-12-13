from pathlib import Path


project_dir = ""

def set_project_dir(path):
    global project_dir
    project_dir = str(Path(path).resolve())
