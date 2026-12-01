"""Back up or restore local SQLite data. Credentials are never copied."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def validate(path: Path) -> None:
    with sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True) as db:
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Backup integrity check failed")
        if db.execute("PRAGMA user_version").fetchone()[0] not in (1,2):
            raise ValueError("Unsupported database version")
        rows = db.execute("SELECT kind,id,project_id,value FROM entities").fetchall()
        entities = {(kind, identifier): json.loads(value) for kind, identifier, _, value in rows}
        if ("profile", "owner") not in entities:
            raise ValueError("Backup has no local profile")

        # Validate stored representations directly: opening a Store would hydrate
        # references and could conceal broken or altered normalized content.
        for (kind, identifier), record in entities.items():
            if kind == "content":
                text = record.get("text")
                if not isinstance(text, str) or hashlib.sha256(text.encode("utf-8")).hexdigest() != identifier:
                    raise ValueError("Invalid content digest or text")

        def content_reference(identifier):
            if not isinstance(identifier, str) or ("content", identifier) not in entities:
                raise ValueError("Dangling or invalid content reference")
            return entities["content", identifier]["text"]

        def context_ranges(value):
            if isinstance(value, dict):
                if "content_ref" in value:
                    text = content_reference(value["content_ref"])
                    start, end = value.get("start"), value.get("end")
                    if type(start) is not int or type(end) is not int or not 0 <= start <= end <= len(text):
                        raise ValueError("Invalid context content range")
                for child in value.values():
                    context_ranges(child)
            elif isinstance(value, list):
                for child in value:
                    context_ranges(child)

        def context_shapes(refs):
            if not isinstance(refs, dict):
                raise ValueError("Invalid context source reference shape")

            def required_reference(ref):
                if not isinstance(ref, dict) or "content_ref" not in ref:
                    raise ValueError("Invalid context content reference shape")
                if "start" not in ref or "end" not in ref:
                    raise ValueError("Invalid context content range shape")

            for field in ("messages", "memories"):
                if field not in refs:
                    continue
                if not isinstance(refs[field], list):
                    raise ValueError("Invalid context source reference collection")
                for ref in refs[field]:
                    required_reference(ref)
                    if field == "memories" and "previous_ref" in ref:
                        required_reference(ref["previous_ref"])
            for field in ("summary", "style"):
                if refs.get(field):
                    required_reference(refs[field])
            if "summary_fragments" in refs:
                fragments = refs["summary_fragments"]
                if not isinstance(fragments, list):
                    raise ValueError("Invalid context summary fragment collection")
                for ref in fragments:
                    required_reference(ref)
                    if not isinstance(ref.get("prefix", ""), str):
                        raise ValueError("Invalid context summary fragment prefix")

        def request_paths(record):
            refs = record["request_refs"]
            fields = {"content", "instruction", "direct_prompt", "submission_prompt_text"}
            if not isinstance(refs, list):
                raise ValueError("Invalid request reference path collection")
            for ref in refs:
                path = ref.get("path") if isinstance(ref, dict) else None
                if (not isinstance(path, list) or len(path) < 2 or path[0] != "request"
                        or not isinstance(path[-1], str) or path[-1] not in fields
                        or "content_ref" not in ref or not isinstance(record.get("request"), dict)):
                    raise ValueError("Invalid request reference path")
                target = record
                for part in path:
                    if isinstance(target, dict) and isinstance(part, str) and part in target:
                        target = target[part]
                    elif isinstance(target, list) and type(part) is int and 0 <= part < len(target):
                        target = target[part]
                    else:
                        raise ValueError("Invalid request reference path")
                if not isinstance(target, str):
                    raise ValueError("Invalid request reference path target")

        def reference(record, target_kind, identifier, label):
            if identifier is None or identifier == "":
                return
            target = entities.get((target_kind, str(identifier)))
            if target is None:
                raise ValueError(f"Dangling {label} reference")
            scope = lambda item: (item.get("project_id"), item.get("photo_project_id"))
            if scope(target) != scope(record):
                raise ValueError(f"Cross-project {label} reference")

        for kind, identifier, project_id, value in rows:
            record = entities[kind, identifier]
            if str(record.get("id")) != identifier:
                raise ValueError(f"Mismatched entity id: {kind}")
            if "content_ref" in record:
                content_reference(record["content_ref"])
            if kind == "context":
                if "source_refs" in record:
                    context_shapes(record["source_refs"])
                context_ranges(record.get("source_refs"))
            if kind == "run":
                context_ranges(record.get("request_refs"))
                if "request_refs" in record:
                    request_paths(record)
            if kind == "conversation_summary":context_ranges(record.get("fragments"))
            if project_id and ("project", project_id) not in entities:
                raise ValueError(f"Dangling project reference: {kind}")
            photo_id = record.get("photo_project_id")
            if photo_id and ("photo_project", photo_id) not in entities:
                raise ValueError(f"Dangling photo project reference: {kind}")
            if kind == "run":
                reference(record, "context", record.get("context_id"), "run context")
                reference(record, "photo_proposal" if photo_id else "proposal", record.get("proposal_id"), "run proposal")
                if record.get("base_revision") is not None:
                    owner_id = photo_id or record.get("project_id")
                    reference(record, "photo_revision" if photo_id else "revision", f"{owner_id}:{record['base_revision']}", "run base revision")
            elif kind in ("proposal", "photo_proposal"):
                reference(record, "run", record.get("run_id"), "proposal run")
            elif kind == "photo_asset":
                reference(record, "run", record.get("run_id"), "photo asset run")
                reference(record, "run", record.get("recovery_run_id"), "photo asset recovery run")
            if kind == "workspace_state":
                # Navigation is an optional bookmark, not a domain child row.
                # Missing objects are cleaned on GET after deletion/restoration.
                # SQL project_id stays null so photo navigation is not a video FK.
                product = record.get("product")
                if product not in ("video", "photo") or identifier != product or project_id is not None:
                    raise ValueError("Invalid workspace navigation record")
                selected = record.get("project_id")
                expected_kind = "project" if product == "video" else "photo_project"
                opposite_kind = "photo_project" if product == "video" else "project"
                if selected and (expected_kind, selected) not in entities and (opposite_kind, selected) in entities:
                    raise ValueError("Workspace project belongs to another product")
                conversation_id = record.get("conversation_id")
                conversation = entities.get(("conversation", conversation_id))
                if conversation_id and (product != "video" or conversation and conversation.get("project_id") != selected):
                    raise ValueError("Workspace conversation belongs to another project")
            if kind == "message" and ("conversation", record["conversation_id"]) not in entities:
                raise ValueError("Dangling conversation reference")
        if db.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("Backup reference integrity check failed")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["backup", "validate", "restore"])
    parser.add_argument("file", type=Path)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--confirm", action="store_true", help="Explicitly replace local data; stop server first")
    args = parser.parse_args()
    db_path = args.data_dir.resolve() / "studio.sqlite3"
    if args.action == "validate":
        validate(args.file)
        print("Backup schema and integrity are valid.")
        return
    if args.action == "backup":
        if not db_path.is_file():
            raise SystemExit("Database not found. Start the application first.")
        if args.file.exists():
            raise SystemExit("Backup destination exists; choose a new filename.")
        args.file.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(f"{db_path.as_uri()}?mode=ro", uri=True) as source:
            with sqlite3.connect(args.file) as target:
                source.backup(target)
        validate(args.file)
        print(f"Backup saved: {args.file.resolve()} (contains project and chat data)")
        return
    validate(args.file)
    if not args.confirm:
        raise SystemExit("Backup validated. Stop the server and repeat with --confirm to replace local data.")
    args.data_dir.mkdir(parents=True, exist_ok=True)
    # Acquire an exclusive write lock: refuse when another process owns a write lock.
    for suffix in ("-wal", "-shm"):
        if Path(str(db_path) + suffix).exists():
            raise SystemExit("Database has WAL files. Stop the server before restoring.")
    existing = sqlite3.connect(db_path, timeout=0.1)
    try:
        existing.execute("BEGIN EXCLUSIVE")
    finally:
        existing.rollback()
        existing.close()
    fd, name = tempfile.mkstemp(prefix="restore-", suffix=".sqlite3", dir=args.data_dir)
    os.close(fd)
    staged = Path(name)
    try:
        with sqlite3.connect(f"{args.file.resolve().as_uri()}?mode=ro", uri=True) as source:
            with sqlite3.connect(staged) as target:
                source.backup(target)
        validate(staged)
        if db_path.exists():
            preserved = db_path.with_name("studio.pre-restore.sqlite3")
            if preserved.exists():
                raise SystemExit("Previous pre-restore backup exists. Move it before restoring again.")
            with sqlite3.connect(db_path) as source:
                with sqlite3.connect(preserved) as target:
                    source.backup(target)
        os.replace(staged, db_path)
    finally:
        staged.unlink(missing_ok=True)
    print("Restored. Previous data retained in studio.pre-restore.sqlite3; backup may restore old memories.")


if __name__ == "__main__":
    main()
