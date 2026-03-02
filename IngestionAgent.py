import os
import re
import uuid
from datetime import datetime
import requests


def GenerateDocumentDescription(FileName, Content="", FilePath=""):
    from Utilities import ClsSettings
    
    ExtractedContent = Content
    if FilePath:
        for Enc in ("utf-8", "utf-8-sig", "cp1252", "latin-1"):
            try:
                with open(FilePath, "r", encoding=Enc) as F:
                    ExtractedContent = F.read()[:8000]
                break
            except (UnicodeDecodeError, OSError):
                pass
    
    if not ExtractedContent:
        return f"{FileName} was ingested but no readable text was extracted."
    
    try:
        Prompt = f"Create one concise paragraph describing this document.\n\nDocument Name: {FileName}\nDocument Content:\n{ExtractedContent}"
        Resp = requests.post(ClsSettings.VEDACORE_QUERY_URL, json={"query": Prompt, "sessionId": "", "model": "", "modelDetails": {}}, timeout=60)
        Desc = " ".join(((Resp.json().get("response") or Resp.json().get("Response") or Resp.json().get("content") or "").strip() or "").split()).strip()
        for Prefix in ("Description:", "Here's", "This document", "The document", "Summary:"):
            Desc = Desc[len(Prefix):].strip().lstrip(":") if Desc.startswith(Prefix) else Desc
        if Desc and Desc.lower() != FileName.lower():
            return Desc
    except Exception:
        pass
    
    Normalized = " ".join((ExtractedContent or "").split()).strip()
    return f"{FileName} discusses: {Normalized[:520]}{'...' if len(Normalized) > 520 else ''}"


def SaveDocument(Req, FileName, FilePath, ContentType, Description, Chunks):
    Context = getattr(Req.get("DbHandler"), "Context", None)
    if not Context or not getattr(Req.get("DbHandler"), "IsReady", False):
        return {"Saved": False, "Message": "Context storage handler is not ready"}
    
    DocId = str(uuid.uuid4())
    Context.Insert({
        "_id": DocId,
        "user_id": "VedaMini",
        "original_name": FileName,
        "saved_name": os.path.basename(FilePath) if FilePath else FileName,
        "file_path": FilePath or "inline",
        "file_type": ContentType,
        "document_summary": Description,
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "FileIndex": DocId,
        "Text": [{"VectorId": f"{DocId}_{Idx}", "Context": Chunk, "PageNo": Idx + 1, "FileName": FileName, "ChunkIndex": Idx} for Idx, Chunk in enumerate(Chunks)],
        "Images": [],
        "Structures": [],
    })
    return {"Saved": True, "FileIndex": DocId, "ChunkCount": len(Chunks)}


def Process(Req):
    from Utilities import ClsSettings, WriteInternalLog

    DiskFilePaths, InputText = Req.get("DiskFilePaths", []) or [], (Req.get("InputText") or "").strip()
    Results, Errors, DocumentDescriptions, StorageOperations = [], [], [], []

    WriteInternalLog("1/4 Ingestion Started", "Ingestion process started", {"Query": f"Training {len(DiskFilePaths)} corpus files{' with inline text' if InputText else ''}", "FileCount": len(DiskFilePaths)})
    
    if InputText:
        FileName = "InlineInput.txt"
        Desc = GenerateDocumentDescription(FileName=FileName, Content=InputText)
        WriteInternalLog("2/4 Document Description", "Document description generated for inline input", {"FileName": FileName, "Description": Desc})
        Chunks = [(InputText or "").strip()] if (InputText or "").strip() else [InputText]
        SaveResult = SaveDocument(Req, FileName, "inline", "text", Desc, Chunks)
        StorageOperations.append({"FileName": FileName, **SaveResult})
        DocumentDescriptions.append({"FileName": FileName, "Description": Desc})
        Results.append({"status": "success", "file_name": FileName, "content": "\n\n".join(Chunks), "metadata": {"type": "text", "source": "inline", "description": Desc, "chunk_count": len(Chunks), "storage_saved": SaveResult.get("Saved", False)}})
    
    for Path in DiskFilePaths:
        Name = os.path.basename(Path)
        
        if not os.path.exists(Path):
            Errors.append({"file": Name, "error": f"File not found: {Path}"})
            continue
        
        if os.path.splitext(Path)[1].lower() != ".txt":
            Errors.append({"file": Name, "error": f"Unsupported extension. Only .txt files are supported."})
            continue
        
        Content = ""
        for Encoding in ["utf-8", "latin-1", "cp1252", "iso-8859-1"]:
            try:
                with open(Path, "r", encoding=Encoding) as F:
                    Content = F.read()
                break
            except UnicodeDecodeError:
                pass
        
        if not Content:
            with open(Path, "rb") as F:
                Content = F.read().decode("utf-8", errors="replace")
        
        Desc = GenerateDocumentDescription(FileName=Name, Content=Content, FilePath=Path)
        Chunks = [(Content or "").strip()] if (Content or "").strip() else [Content]
        WriteInternalLog("3/4 Document Processing", "Document description generated for text file", {"FileName": Name, "Description": Desc, "ChunkCount": len(Chunks)})
        SaveResult = SaveDocument(Req, Name, Path, "text", Desc, Chunks)
        StorageOperations.append({"FileName": Name, **SaveResult})
        DocumentDescriptions.append({"FileName": Name, "Description": Desc})
        Results.append({"status": "success", "file_name": Name, "content": "\n\n".join(Chunks), "metadata": {"type": "text", "source": Path, "description": Desc, "chunk_count": len(Chunks), "storage_saved": SaveResult.get("Saved", False)}})
    
    SavedCount = sum(1 for Op in StorageOperations if Op.get("Saved"))
    WriteInternalLog("4/4 Ingestion Complete", "Ingestion process completed", {"TotalFiles": len(DiskFilePaths), "SuccessCount": len(Results), "ErrorCount": len(Errors), "StorageSavedCount": SavedCount})
    
    Parts = [f"### {Item.get('file_name', 'UnknownFile')}\n{(Item.get('content') or '').strip()[:ClsSettings.MAX_CONTEXT_CHARS_PER_FILE]}" for Item in Results if (Item.get('content') or '').strip()]
    
    Req["ProcessedData"] = {"Results": Results, "Errors": Errors, "DocumentDescriptions": DocumentDescriptions, "StorageOperations": StorageOperations, "StorageSavedCount": SavedCount, "SuccessCount": len(Results), "ErrorCount": len(Errors)}
    Req["Context"] = "\n\n".join(Parts)
    return Req