import React, {useEffect, useState} from 'react';

const NUMBERS = [
  ['concurrency', 'Parallel requests', 'Upper bound on requests in flight. RPM/TPM caps still pace them.'],
  ['retries', 'Retries per failed batch', '0 disables automatic retry. Credential, quota and budget errors never retry.'],
  ['chunk_units', 'Text blocks per discovery batch', 'Use 8 with 7,000 characters to reuse caches from earlier runs.'],
  ['chunk_chars', 'Characters per discovery batch', 'Counts block text plus neighbouring context and identifiers.'],
  ['link_batch_size', 'Spellings per linking group', 'Identical spellings are merged before linking.'],
  ['link_input_chars', 'Characters per linking request', '60,000 suits most models; large-context models can use more.'],
];
const STAGES = [['vision', 'Visual transcription'], ['discovery', 'Term discovery'], ['linking', 'Linking'], ['explanation', 'Explanations']];
const EFFORTS = [['default', 'Model default'], ['none', 'None'], ['minimal', 'Minimal'], ['low', 'Low'], ['medium', 'Medium'], ['high', 'High']];

export function ThroughputSettings({config, busy, onSave}) {
  const [draft, setDraft] = useState(config.throughput);
  useEffect(() => {setDraft(config.throughput);}, [config.throughput]);
  const ranges = config.throughput_ranges;
  const valid = NUMBERS.every(([key]) => {
    const value = Number(draft[key]);
    return Number.isInteger(value) && value >= ranges[key][0] && value <= ranges[key][1];
  });
  return <form className="settings-section" noValidate onSubmit={e => {
    e.preventDefault();
    if (valid) onSave({...Object.fromEntries(NUMBERS.map(([key]) => [key, Number(draft[key])])), reasoning: draft.reasoning});
  }}>
    <h2>Throughput</h2>
    <p>Settings apply to the next operation. Batches run in parallel within your RPM/TPM caps; results are applied in document order.</p>
    <fieldset className="rate-fields" disabled={busy}>
      {NUMBERS.map(([key, label, help]) => <label key={key}>{label}
        <input inputMode="numeric" value={draft[key]} onChange={e => setDraft({...draft, [key]: e.target.value})}/>
        <span className="muted">{help} Range {ranges[key][0].toLocaleString()}–{ranges[key][1].toLocaleString()}.</span></label>)}
    </fieldset>
    <fieldset className="rate-fields" disabled={busy}><legend>Reasoning effort by stage</legend>
      {STAGES.map(([stage, label]) => <label key={stage}>{label}
        <select aria-label={`${label} reasoning effort`} value={draft.reasoning[stage]}
          onChange={e => setDraft({...draft, reasoning: {...draft.reasoning, [stage]: e.target.value}})}>
          {EFFORTS.map(([value, name]) => <option key={value} value={value}>{name}</option>)}
        </select></label>)}
      <p className="muted">Sent only to OpenAI and Groq GPT-OSS models; other providers keep their defaults. A model that rejects the field is retried once without it. Lower effort is faster and cheaper but may miss harder aliases. "Model default" keeps earlier cached results reusable.</p>
    </fieldset>
    <div className="actions"><button className="primary" disabled={busy || !valid}>Save throughput settings</button>
      <button type="button" disabled={busy} onClick={() => onSave(config.throughput_defaults)}>Use default throughput</button></div>
  </form>;
}
