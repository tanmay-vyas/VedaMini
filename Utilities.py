import copy
import json
import os
import threading
from datetime import datetime


def WriteInternalLog(CurrentStep, EventDescription, Payload):
    from Utilities import ClsSettings

    if not getattr(ClsSettings, "RESPONSE_INTERNAL_LOG_ENABLED", True):
        return

    Ts = datetime.now().strftime("%d %b %Y %I:%M:%S %p")
    BaseDir = os.path.dirname(os.path.abspath(__file__))
    LogPath = ClsSettings.RESPONSE_INTERNAL_LOG_FILE if os.path.isabs(ClsSettings.RESPONSE_INTERNAL_LOG_FILE) else os.path.join(BaseDir, ClsSettings.RESPONSE_INTERNAL_LOG_FILE)
    ReadablePath = ClsSettings.RESPONSE_INTERNAL_READABLE_LOG_FILE if os.path.isabs(ClsSettings.RESPONSE_INTERNAL_READABLE_LOG_FILE) else os.path.join(BaseDir, ClsSettings.RESPONSE_INTERNAL_READABLE_LOG_FILE)

    os.makedirs(os.path.dirname(LogPath), exist_ok=True)

    with open(LogPath, "a", encoding="utf-8") as F:
        F.write(json.dumps({"Step": CurrentStep, "Timestamp": Ts, "Description": EventDescription, "Data": Payload}, ensure_ascii=False, default=str) + "\n")

    with open(ReadablePath, "a", encoding="utf-8") as F:
        F.write(f"{'=' * 100}\nStep: {CurrentStep}\nTimestamp: {Ts}\nDescription: {EventDescription}\n{'-' * 100}\n")
        if isinstance(Payload, dict):
            F.write("\n".join(f"{K}: {json.dumps(V, ensure_ascii=False, indent=2) if isinstance(V, (dict, list)) else str(V)}" for K, V in Payload.items() if V is not None and V != "") + "\n")
        else:
            F.write(f"Payload: {Payload}\n")
        F.write("\n")


class ClsSettings:
    APP_NAME = "VedaMini"
    HOST = "127.0.0.1"
    PORT = 5012
    DEBUG = True
    OLLAMA_URL = "http://localhost:11434/api/generate"
    OLLAMA_MODEL = "llama3.2"
    OLLAMA_JSON_MODEL = "ministral-3:8b"
    OLLAMA_TIMEOUT_SECONDS = 120
    VEDACORE_QUERY_URL = "http://127.0.0.1:5011/Query"
    RESPONSE_INTERNAL_LOG_ENABLED = True
    RESPONSE_INTERNAL_LOG_FILE = "Logs/ResponseAgentInternal.log"
    RESPONSE_INTERNAL_READABLE_LOG_FILE = "Logs/ResponseAgentInternalReadable.log"
    STORAGE_BACKEND = "json-file"
    CONTEXT_STORE_FILE = "Corpus/ContextStore.json"
    INGESTION_AGENT_NAME = "IngestionAgent"
    RESPONSE_AGENT_NAME = "ResponseAgent"
    CORPUS_FOLDER_NAME = "Corpus"
    SUPPORTED_FILE_EXTENSIONS = [".txt"]
    MAX_CONTEXT_CHARS_PER_FILE = 6000
    MULTIPLE_DOCUMENTS_THRESHOLD = 2
    INGESTION_AGENT_DIRECT_SEARCH_TEXT = None 

class ClsDbHandler:
    def __init__(self):
        self.FilePath = os.path.join(os.path.dirname(os.path.abspath(__file__)), ClsSettings.CONTEXT_STORE_FILE)
        self.Lock = threading.RLock()
        self.Documents = []
        os.makedirs(os.path.dirname(self.FilePath), exist_ok=True)
        
        if os.path.isfile(self.FilePath):
            with open(self.FilePath, "r", encoding="utf-8") as F:
                Data = json.load(F)
            self.Documents = Data.get("Documents", []) if isinstance(Data, dict) else []
        else:
            self.Documents = []
            with open(self.FilePath, "w", encoding="utf-8") as F:
                json.dump({"Documents": self.Documents}, F, ensure_ascii=False, indent=2)
        
        self.Context = self
        self.IsReady = True
    
    def Insert(self, Document):
        with self.Lock:
            if not isinstance(Document, dict) or not Document.get("_id"):
                raise ValueError("Document must be a dict with '_id'")
            if any(D.get("_id") == Document["_id"] for D in self.Documents):
                raise ValueError(f"Duplicate _id: {Document['_id']}")
            self.Documents.append(copy.deepcopy(Document))
            with open(self.FilePath, "w", encoding="utf-8") as F:
                json.dump({"Documents": self.Documents}, F, ensure_ascii=False, indent=2)
            return Document["_id"]
    
    def DeleteAll(self):
        with self.Lock:
            Count = len(self.Documents)
            self.Documents = []
            with open(self.FilePath, "w", encoding="utf-8") as F:
                json.dump({"Documents": self.Documents}, F, ensure_ascii=False, indent=2)
            return Count
    
    def Find(self, Filter=None):
        with self.Lock:
            if not Filter:
                return copy.deepcopy(self.Documents)
            return [copy.deepcopy(D) for D in self.Documents 
                    if all(D.get(K) == V for K, V in Filter.items())]
