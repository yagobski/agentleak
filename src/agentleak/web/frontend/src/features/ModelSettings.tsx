// SPDX-FileCopyrightText: 2026 AgentLeak contributors
// SPDX-License-Identifier: MIT
import { useEffect, useState } from "react"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { api } from "@/lib/api"

export function ModelSettings({ onSave }: { onSave?: () => void }) {
  const [saved, setSaved] = useState({ model: "", base_url: "", api_key_set: false })
  const [key, setKey] = useState("")
  const [message, setMessage] = useState("")
  const [busy, setBusy] = useState(true)
  useEffect(() => {
    api.accountModel().then(setSaved).catch(e => setMessage(e.message)).finally(() => setBusy(false))
  }, [])
  async function submit(clear = false) {
    setBusy(true)
    try {
      if (clear) await api.clearModel()
      setSaved(clear ? { model: "", base_url: "", api_key_set: false } :
        await api.saveModel({ model: saved.model, base_url: saved.base_url, api_key: key }))
      setKey("")
      setMessage(clear ? "Account model removed." : "Model saved.")
      onSave?.()
    } catch (e) { setMessage((e as Error).message) }
    finally { setBusy(false) }
  }
  return <form className="space-y-3 text-sm" onSubmit={e => { e.preventDefault(); void submit() }}>
    <h3 className="font-medium">Account model</h3>
    <p className="text-xs text-muted-foreground">Use an OpenAI-compatible endpoint. The server stores this default for benchmarks and projects. Changing the URL clears the previous key.</p>
    <div className="grid gap-3 sm:grid-cols-2">
      <label className="space-y-1">Base URL
        <Input type="url" required placeholder="http://localhost:11434/v1" value={saved.base_url} onChange={e => setSaved({ ...saved, base_url: e.target.value })} />
      </label>
      <label className="space-y-1">Model ID
        <Input required placeholder="llama3.2" value={saved.model} onChange={e => setSaved({ ...saved, model: e.target.value })} />
      </label>
    </div>
    <label className="block space-y-1">API key
      <Input autoComplete="new-password" type="password" placeholder={saved.api_key_set ? "Leave blank to keep current key" : "Optional for local models"} value={key} onChange={e => setKey(e.target.value)} />
    </label>
    <div className="flex flex-wrap items-center gap-2">
      <Button disabled={busy} type="submit">Save model</Button>
      {!onSave && <Button disabled={busy} variant="outline" type="button" onClick={() => submit(true)}>Clear model</Button>}
      <span role="status">{message}</span>
    </div>
  </form>
}
