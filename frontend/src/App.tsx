import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import {
  Activity, BookOpen, CircleHelp, Code2, Layers, ListChecks, LogOut, ScrollText, ShieldCheck, Terminal,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import ApiExplorer from "./ApiExplorer";
import AuditTrail from "./AuditTrail";
import CoordinatorBoard from "./CoordinatorBoard";
import { callApi, ApiError } from "./api";
import Knowledge, { sourceModules } from "./Knowledge";
import Quiz from "./Quiz";
import BookLink from "./BookLink";
import TaskConsole from "./TaskConsole";
import type { Session, SourceView } from "./types";

export const knowledgePages = ["About this Project", "From the Book", "Code Explained", "Tools & Frameworks", "Term Glossary", "API Explorer"];
export const workspacePages = ["Coordinator Board", "Task Console", "Audit Trail"];
const icons: Record<string, LucideIcon> = {
  "About this Project": BookOpen, "Code Explained": Code2, "Tools & Frameworks": Layers,
  "Term Glossary": ScrollText, "API Explorer": Terminal, "Coordinator Board": Activity,
  "Task Console": ListChecks, "Audit Trail": ShieldCheck, "Check My Understanding": CircleHelp,
};

export default function App() {
  const [keyDraft, setKeyDraft] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [session, setSession] = useState<Session | null>(null);
  const [page, setPage] = useState("About this Project");
  const [module, setModule] = useState<string>(sourceModules[0]);
  const [source, setSource] = useState("");
  const [authError, setAuthError] = useState("");

  useEffect(() => {
    if (!apiKey || page !== "Code Explained") return;
    callApi<SourceView>(`/api/v1/knowledge/source/${module}`, apiKey)
      .then((view) => setSource(`# ${view.path}\n\n${view.source}`))
      .catch((caught: unknown) => setSource(caught instanceof Error ? caught.message : "Source unavailable"));
  }, [apiKey, module, page]);

  const connect = async (event: FormEvent) => {
    event.preventDefault();
    setAuthError("");
    try {
      const identity = await callApi<Session>("/api/v1/session", keyDraft);
      setApiKey(keyDraft);
      setSession(identity);
      setKeyDraft("");
    } catch (caught) {
      setAuthError(caught instanceof ApiError ? caught.message : "Could not reach the API");
    }
  };

  const disconnect = () => {
    setApiKey("");
    setSession(null);
    setSource("");
    setPage("About this Project");
  };

  if (!session) {
    return (
      <main className="login-shell">
        <section className="login-card card">
          <span className="brand-icon"><Activity size={20} /></span>
          <h1>P28 Task Coordinator</h1>
          <p>Enter the API key for your tenant. The key stays in memory and is sent with each request.</p>
          <form onSubmit={connect}>
            <label htmlFor="api-key">API key</label>
            <input id="api-key" type="password" autoComplete="off" placeholder="Enter your API key"
              value={keyDraft} onChange={(event) => setKeyDraft(event.target.value)} required />
            <button className="primary" type="submit">Connect</button>
          </form>
          {authError && <p className="error-note" role="alert">{authError}</p>}
          <p className="muted-note">An operator key can submit, acquire, renew, write and reclaim. A viewer key can only read.</p>
        </section>
      </main>
    );
  }

  const nav = (label: string) => {
    const Icon = icons[label] ?? Layers;
    return (
      <button key={label} className={`nav-item ${page === label ? "active" : ""}`}
        aria-current={page === label ? "page" : undefined} onClick={() => setPage(label)}>
        <Icon size={16} /><span>{label}</span>
      </button>
    );
  };

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand"><span className="brand-icon"><Activity size={20} /></span><div>P28<span>TASK COORDINATOR</span></div></div>
        <div className="project-switch">
          <span className="project-icon">P28</span>
          <div><strong>{session.tenant_id}</strong><small>{session.caller_id} / {session.role}</small></div>
        </div>
        <span className="nav-label">KNOWLEDGE BASE</span>
        <nav aria-label="Knowledge Base">{knowledgePages.map(nav)}</nav>
        <span className="nav-label">WORKSPACE</span>
        <nav aria-label="Workspace">{workspacePages.map(nav)}</nav>
        <div className="sidebar-bottom">
          <button className={`nav-item ${page === "Check My Understanding" ? "active" : ""}`}
            aria-current={page === "Check My Understanding" ? "page" : undefined}
            onClick={() => setPage("Check My Understanding")}>
            <CircleHelp size={16} /><span>Check My Understanding</span>
          </button>
          <button className="nav-item" onClick={disconnect}><LogOut size={16} /><span>Disconnect</span></button>
        </div>
      </aside>
      <main className="content">
        <p className="connected-line">Connected workspace: {session.tenant_id} as {session.role}</p>
        {page === "About this Project" || page === "Tools & Frameworks" || page === "Term Glossary" || page === "Code Explained" ? (
          <Knowledge page={page} module={module} setModule={setModule} source={source} />
        ) : null}
        {page === "API Explorer" && <ApiExplorer />}
        {page === "Coordinator Board" && <CoordinatorBoard apiKey={apiKey} canRun={session.role === "operator"} />}
        {page === "Task Console" && <TaskConsole apiKey={apiKey} canWrite={session.role === "operator"} />}
        {page === "Audit Trail" && <AuditTrail apiKey={apiKey} />}
        {page === "From the Book" && <BookLink />}
        {page === "Check My Understanding" && <Quiz />}
      </main>
    </div>
  );
}
