import os
from flask import Flask, jsonify, render_template, request
from IngestionAgent import Process as RunIngestionAgent
from ResponseAgent import Process as RunResponseAgent
from Utilities import ClsSettings, ClsDbHandler

CurrentDirectory = os.path.dirname(os.path.abspath(__file__))
App = Flask(__name__, template_folder=os.path.join(CurrentDirectory, "templates"), static_folder=os.path.join(CurrentDirectory, "static"))
CorpusDirectory = os.path.join(CurrentDirectory, ClsSettings.CORPUS_FOLDER_NAME)
os.makedirs(CorpusDirectory, exist_ok=True)
DbHandler = ClsDbHandler()

@App.route("/", methods=["GET"])
def Root():
    return render_template("index.html")

@App.route("/Api/ReadableLog", methods=["GET"])
def GetReadableLog():
    ResponseLogFilePath = os.path.join(CurrentDirectory, ClsSettings.RESPONSE_INTERNAL_READABLE_LOG_FILE)
        
    with open(ResponseLogFilePath, "r", encoding="utf-8") as File:
        Content = File.read()
    
    Entries = [{"Content": Entry.strip()} for Entry in Content.split("=" * 100) if Entry.strip()]
    Entries.reverse()
    Limit = max(1, min(500, int(request.args.get("limit", "50"))))
    
    return jsonify({"Error": False, "Data": Entries[:Limit], "Total": len(Entries)})

@App.route("/Api/TrainCorpus", methods=["POST"])
def TrainCorpus():
    Paths = [os.path.join(CorpusDirectory, Name) for Name in sorted(os.listdir(CorpusDirectory)) 
             if os.path.isfile(os.path.join(CorpusDirectory, Name)) 
             and os.path.splitext(Name)[1].lower() in ClsSettings.SUPPORTED_FILE_EXTENSIONS]
    
    DeletedCount = DbHandler.Context.DeleteAll()
    ReqData = RunIngestionAgent({"DiskFilePaths": Paths, "InputText": "", "DbHandler": DbHandler})
    
    return jsonify({
        "Error": False,
        "Message": "Corpus training complete",
        "ResetCorpus": {"Error": False, "Message": "Old corpus context deleted", "DeletedCount": DeletedCount},
        "ProcessedData": ReqData.get("ProcessedData", {}),
    })

@App.route("/GetResponse", methods=["POST"])
def GetResponse():
    Data = request.get_json(silent=True) or {}
    ReqData = RunResponseAgent({"Query": Data.get("Query", ""), "Context": Data.get("Context", ""), "DbHandler": DbHandler})
    
    return jsonify({
        "Error": bool(ReqData.get("HasError")),
        "IngestionAgent": ClsSettings.INGESTION_AGENT_NAME,
        "ResponseAgent": ClsSettings.RESPONSE_AGENT_NAME,
        "ProcessedData": ReqData.get("ProcessedData", {}),
        "ContextPreview": (ReqData.get("SelectedContextPreview", "") or "")[:1000],
        "Response": ReqData.get("FinalLLMResponse", ""),
    })

if __name__ == "__main__":
    App.run(debug=ClsSettings.DEBUG, host=ClsSettings.HOST, port=ClsSettings.PORT)