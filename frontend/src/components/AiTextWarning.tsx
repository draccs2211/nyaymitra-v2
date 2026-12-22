/** Sentences in a client's file addressed to an AI, taken out before the model read the file (doc_guard). */
export function AiTextWarning({ warnings, message }: { warnings?: { ref: string; quote: string }[]; message: string }) {
  if (!warnings || warnings.length === 0) return null;
  return (
    <div className="alert alert-danger" role="alert">
      <p>{message}</p>
      <ul>{warnings.map((w, n) => <li key={n}><span className="tag">{w.ref}</span> “{w.quote}”</li>)}</ul>
    </div>
  );
}
