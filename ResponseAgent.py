import json
import re
import requests

RELEVANCE_PROMPT = """Score document relevance for the user query. Return STRICT JSON only.
Schema: {{"DocumentScores":[{{"FileName":"<name>","RelevanceScore":0.85}}]}}
Rules: FileName must match exactly. RelevanceScore is 0 to 1. Higher = more relevant.

UserQuery: {query}
Documents:
{documents}"""

RESPONSE_PROMPT = """You are Veda Response Agent, an expert at providing clear, accurate answers from technical documentation.

ANSWER GUIDELINES:
1. Use ONLY information from the provided corpus context below
2. Answer directly and naturally, matching the question style
3. Include relevant technical details and specifications when appropriate
4. Use plain, professional language - NO JSON, code blocks, or markdown tables
5. Be concise but complete - provide sufficient context for understanding

USER QUESTION:
{query}

CORPUS CONTEXT:
{context}

ANSWER:"""

MULTI_DOC_RESPONSE = """I found {count} documents that might answer your question. Which one would you like to know about?

{documents}

Please ask your question again and mention the specific document or topic you're interested in."""


def Process(Req):
    from Utilities import ClsSettings, WriteInternalLog

    Query, Db = (Req.get("Query") or "").strip(), Req.get("DbHandler")
    Req["FinalLLMResponse"] = ""

    WriteInternalLog("1/6 Query Received", "Response process started", {"Query": Query})

    if not Query:
        WriteInternalLog("1/6 Empty Query", "Query was empty, skipping", {})
        return Req

    Normalize = lambda T: " ".join((str(T) if T else "").split()).strip()
    
    Context = getattr(Db, "Context", None)
    Docs = Context.Find({})
    Docs.sort(key=lambda D: D.get("timestamp", ""), reverse=True)
    Catalog = [{"DocumentId": str(D.get("_id")), "FileName": Normalize(D.get("original_name", "")) or str(D.get("_id")), "Description": Normalize(D.get("document_summary", ""))} for D in Docs]
    
    Req["IntentDocumentCatalogCount"] = len(Catalog)

    DirectSearchText = getattr(ClsSettings, "INGESTION_AGENT_DIRECT_SEARCH_TEXT", None)
    if DirectSearchText:
        Selected = [{**D, "RelevanceScore": 1.0} for D in Catalog if DirectSearchText in (D.get("FileName", "") or "") or DirectSearchText in (D.get("Description", "") or "")]
        WriteInternalLog("2/6 Direct Search", "Bypassed relevance scoring - direct search by ingestion_agent_text", {"SearchText": DirectSearchText, "MatchCount": len(Selected), "Documents": [D.get("FileName") for D in Selected], "NoMatch": len(Selected) == 0})
    else:
        FileNameMap, Lines = {}, []
        for Doc in Catalog:
            Name = Normalize(Doc.get("FileName", ""))
            if Name:
                FileNameMap.setdefault(Name.lower(), []).append(str(Doc["DocumentId"]).strip())
            Lines.append(f"- FileName: {Name} | Description: {Doc.get('Description', '')[:450]}")

        Prompt = RELEVANCE_PROMPT.format(query=Query, documents="\n".join(Lines))

        Resp = requests.post(ClsSettings.OLLAMA_URL, json={"model": ClsSettings.OLLAMA_JSON_MODEL, "prompt": Prompt, "stream": False, "options": {"temperature": 0.1}}, timeout=ClsSettings.OLLAMA_TIMEOUT_SECONDS)
        Raw = Normalize(Resp.json().get("response", ""))

        WriteInternalLog("2/6 Relevance LLM", "Relevance scoring prompt and response", {"Model": ClsSettings.OLLAMA_JSON_MODEL, "Prompt": Prompt, "Response": Raw})

        Parsed = {}
        if Raw:
            try:
                Parsed = json.loads(Raw)
            except json.JSONDecodeError:
                Match = re.search(r"\{[\s\S]*\}", Raw)
                Parsed = json.loads(Match.group(0)) if Match else {}

        Scores = {}
        for Item in Parsed.get("DocumentScores", []):
            if isinstance(Item, dict):
                NameRaw = Normalize(str(Item.get("FileName", "") or Item.get("Name", ""))).lower()
                Matched = FileNameMap.get(NameRaw, [])
                ScoreVal = Item.get("RelevanceScore", Item.get("Score", Item.get("Relevance")))
                Score = max(0.0, min(1.0, float(ScoreVal) / 100.0 if float(ScoreVal) > 1 else float(ScoreVal)))
                for DocId in Matched:
                    if Score > Scores.get(DocId, 0.0):
                        Scores[DocId] = Score

        if not Scores:
            Tokens = [T for T in re.split(r"[^a-zA-Z0-9]+", Query.lower()) if len(T) > 2]
            Ranked = [(sum(1 for T in Tokens if T in f"{Doc.get('FileName', '')} {Doc.get('Description', '')}".lower()), Doc) for Doc in Catalog]
            Ranked.sort(key=lambda X: X[0], reverse=True)
            Top = Ranked[0][0] if Ranked else 1
            Scores = {Doc.get("DocumentId", ""): max(0.0, min(1.0, S / float(Top))) for S, Doc in Ranked}

        Selected = sorted([{**Doc, "RelevanceScore": Scores.get(Doc.get("DocumentId", ""), 0.0)} for Doc in Catalog if Scores.get(Doc.get("DocumentId", ""), 0.0) >= 0.35], key=lambda X: X.get("RelevanceScore", 0.0), reverse=True)
    Req["SelectedDocuments"], Req["SelectedDocumentCount"] = Selected, len(Selected)

    if not DirectSearchText:
        WriteInternalLog("3/6 Relevance Scoring", "Documents scored and selected", {"SelectedCount": len(Selected), "Scores": {D.get("FileName"): D.get("RelevanceScore") for D in Selected}})

    if len(Selected) >= getattr(ClsSettings, "MULTIPLE_DOCUMENTS_THRESHOLD", 2):
        DocList = [f"• **{Doc.get('FileName')}**" + (f"\n  {Doc.get('Description', '').strip()}" if Doc.get('Description', '').strip() else "") for Doc in Selected]
        Req["FinalLLMResponse"] = MULTI_DOC_RESPONSE.format(
            count=len(Selected),
            documents="\n\n".join(["\n".join([DocList[i*2], DocList[i*2+1]]) if i*2+1 < len(DocList) else DocList[i*2] for i in range((len(DocList)+1)//2)])
        )
        Req["HasError"], Req["RequiresRefinement"] = False, True
        WriteInternalLog("4/6 Multiple Documents", "User asked to refine - multiple documents matched", {"SelectedCount": len(Selected)})
        return Req

    Parts = []
    for Meta in Selected:
        DocId = Meta.get("DocumentId")
        if DocId:
            Docs = Context.Find({"_id": DocId})
            Doc = Docs[0] if Docs else None
            if Doc:
                Name = Normalize(Doc.get("original_name", "")) or DocId
                Summary = Normalize(Doc.get("document_summary", ""))
                Chunks = [Normalize(Item.get("Context", "")) for Item in (Doc.get("Text", []) or []) if Normalize(Item.get("Context", ""))]
                Parts.append(f"### Document: {Name}\nDescription: {Summary}\nContent:\n{chr(10).join(Chunks)}")
    
    ContextText = "\n\n".join(Parts)

    WriteInternalLog("4/6 Context Built", "Context assembled from selected documents", {"ContextLength": len(ContextText), "DocumentCount": len(Parts)})

    if not ContextText:
        Req["SelectedContextPreview"], Req["FinalLLMResponse"], Req["HasError"] = "", "I could not find relevant information in the trained corpus for this question.", False
        WriteInternalLog("5/6 No Context", "No relevant context found for query", {"Query": Query})
        return Req
    
    Req["SelectedContextPreview"] = ContextText
    Prompt = RESPONSE_PROMPT.format(query=Query, context=ContextText)
    Resp = requests.post(ClsSettings.OLLAMA_URL, json={"model": ClsSettings.OLLAMA_MODEL, "prompt": Prompt, "stream": False, "options": {"temperature": 0.2}}, timeout=ClsSettings.OLLAMA_TIMEOUT_SECONDS)
    Answer = Normalize(Resp.json().get("response", "")).strip()

    WriteInternalLog("5/6 Response LLM", "Response prompt and answer", {"Model": ClsSettings.OLLAMA_MODEL, "Prompt": Prompt, "Response": Answer})
    
    if Answer.startswith("```") and Answer.endswith("```"):
        Lines = Answer.splitlines()
        Answer = "\n".join(Lines[1:-1]).strip() if len(Lines) >= 3 else Answer
    Req["FinalLLMResponse"], Req["HasError"] = Normalize(Answer), False

    WriteInternalLog("6/6 Response LLM", "Response prompt and answer", {"Model": ClsSettings.OLLAMA_MODEL, "Prompt": Prompt, "Response": Req["FinalLLMResponse"]})

    return Req