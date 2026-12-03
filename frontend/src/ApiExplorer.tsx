import { useEffect, useState } from "react";
import { Code2 } from "lucide-react";

export interface Operation { method: string; path: string; summary: string; tag: string }

export function operationsFrom(spec: { paths?: Record<string, Record<string, { summary?: string; tags?: string[] }>> }): Operation[] {
  const rows: Operation[] = [];
  for (const [path, item] of Object.entries(spec.paths ?? {})) {
    for (const [method, operation] of Object.entries(item)) {
      rows.push({ method: method.toUpperCase(), path, summary: operation.summary ?? "", tag: operation.tags?.[0] ?? "General" });
    }
  }
  return rows;
}

export default function ApiExplorer() {
  const [operations, setOperations] = useState<Operation[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    fetch("/openapi.json")
      .then((response) => {
        if (!response.ok) throw new Error(`OpenAPI unavailable (${response.status})`);
        return response.json();
      })
      .then((spec) => setOperations(operationsFrom(spec)))
      .catch((caught: Error) => setError(caught.message));
  }, []);

  return (
    <section className="fade-in">
      <div className="section-heading">
        <span className="eyebrow">KNOWLEDGE BASE / P28</span>
        <h1>API Explorer</h1>
        <p>Every operation listed from the live OpenAPI document, with the Swagger UI embedded below. Send requests with the key you connected with.</p>
      </div>
      {error && <div className="notice" role="alert">{error}</div>}
      <div className="card api-list">
        <Code2 className="teal" />
        <table aria-label="API operations">
          <thead><tr><th>Method</th><th>Path</th><th>Tag</th><th>Summary</th></tr></thead>
          <tbody>
            {operations.map((op) => (
              <tr key={`${op.method} ${op.path}`}>
                <td><span className={`method method-${op.method.toLowerCase()}`}>{op.method}</span></td>
                <td><code>{op.path}</code></td>
                <td>{op.tag}</td>
                <td>{op.summary}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <iframe className="swagger-frame" title="Swagger UI" src="/docs" />
    </section>
  );
}
