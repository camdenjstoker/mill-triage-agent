import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useNavigate } from 'react-router'
import type { Mill } from '../api'
import { MILLS, api } from '../api'
import { Card, ErrorNote, Spinner, button, cx, input } from '../ui'

// Real reports from the golden set, to try the agent on in one click.
const EXAMPLES: { label: string; mill: Mill; asset_id: string; description: string; urgent: boolean }[] = [
  { label: 'Cracked headrig blades', mill: 'sawmill', asset_id: 'SM-HR-01', urgent: true,
    description: 'Headrig blade cracked again, third blade today. Guides look chewed up.' },
  { label: 'Gas alarm at the bleach mixer', mill: 'pulp_paper', asset_id: 'BLEACH-CLO2-01', urgent: true,
    description: 'Strong bleach smell at the D1 mixer and the gas monitor is alarming at 0.3 ppm. Two operators say their throats are burning.' },
  { label: 'Canter feed rolls (no past fix)', mill: 'sawmill', asset_id: 'SM-CANT-01', urgent: false,
    description: 'Canter feed rolls not closing on the cant.' },
  { label: 'Hot press bearing', mill: 'pulp_paper', asset_id: 'PM3-PRESS-01', urgent: false,
    description: '2nd press tending side bearing is growling and the housing is hot to touch. Vibration way up since night shift.' },
]

export default function NewReport() {
  const navigate = useNavigate()
  const qc = useQueryClient()
  const assets = useQuery({ queryKey: ['assets'], queryFn: api.assets, staleTime: Infinity })
  const [reporter, setReporter] = useState('')
  const [mill, setMill] = useState<Mill>('sawmill')
  const [assetId, setAssetId] = useState('')
  const [description, setDescription] = useState('')
  const [urgent, setUrgent] = useState(false)

  const submit = useMutation({
    mutationFn: api.submit,
    onSuccess: (run) => {
      qc.invalidateQueries({ queryKey: ['runs'] })
      navigate(`/runs/${encodeURIComponent(run.thread_id)}`)
    },
  })

  const millAssets = (assets.data ?? []).filter((a) => a.mill === mill)
  const areas = [...new Set(millAssets.map((a) => a.area))]

  return (
    <div className="mx-auto flex max-w-3xl flex-col gap-5">
      <header>
        <h1 className="m-0 text-2xl font-semibold">New report</h1>
        <p className="mt-1 mb-0 text-sm text-muted">Say what you see or hear, in your own words. The agent rates it, finds how it was fixed before and drafts the work order.</p>
      </header>

      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="text-muted">Try one:</span>
        {EXAMPLES.map((ex) => (
          <button
            key={ex.label}
            type="button"
            className="rounded-full border border-line bg-surface px-3 py-1.5 hover:bg-subtle"
            onClick={() => {
              setMill(ex.mill); setAssetId(ex.asset_id); setDescription(ex.description); setUrgent(ex.urgent)
              setReporter((r) => r || 'Demo user (A shift)')
            }}
          >
            {ex.label}
          </button>
        ))}
      </div>

      <Card className="p-6">
        <form
          className="flex flex-col gap-5"
          onSubmit={(e) => {
            e.preventDefault()
            submit.mutate({ reporter, mill, asset_id: assetId, description, reporter_says_urgent: urgent })
          }}
        >
          <div className="flex flex-col gap-1.5">
            <label htmlFor="reporter" className="text-sm font-semibold">Your name and shift</label>
            <input id="reporter" className={input} required maxLength={80} placeholder="e.g. Dana M. (A shift)" value={reporter} onChange={(e) => setReporter(e.target.value)} />
          </div>

          <fieldset className="m-0 flex flex-col gap-1.5 border-0 p-0">
            <legend className="mb-1.5 text-sm font-semibold">Mill</legend>
            <div className="flex overflow-hidden rounded-md border border-line text-sm" style={{ width: 'fit-content' }}>
              {(Object.keys(MILLS) as Mill[]).map((m, i) => (
                <label key={m} className={cx('cursor-pointer px-4 py-2', i > 0 && 'border-l border-line', mill === m ? 'bg-subtle font-semibold' : 'bg-surface')}>
                  <input type="radio" name="mill" value={m} checked={mill === m} className="sr-only"
                    onChange={() => { setMill(m); setAssetId('') }} />
                  {MILLS[m]}
                </label>
              ))}
            </div>
          </fieldset>

          <div className="flex flex-col gap-1.5">
            <label htmlFor="asset" className="text-sm font-semibold">Machine</label>
            <select id="asset" className={input} required value={assetId} onChange={(e) => setAssetId(e.target.value)}>
              <option value="">{assets.isPending ? 'Loading machines' : 'Pick the machine'}</option>
              {areas.map((area) => (
                <optgroup key={area} label={area}>
                  {millAssets.filter((a) => a.area === area).map((a) => (
                    <option key={a.asset_id} value={a.asset_id}>{a.name} ({a.asset_id})</option>
                  ))}
                </optgroup>
              ))}
            </select>
          </div>

          <div className="flex flex-col gap-1.5">
            <label htmlFor="description" className="text-sm font-semibold">What's wrong?</label>
            <textarea id="description" className={cx(input, 'min-h-28 resize-y')} required maxLength={2000}
              placeholder="What you see, hear or smell, and what the machine is doing"
              value={description} onChange={(e) => setDescription(e.target.value)} />
          </div>

          <label className="flex items-start gap-2.5 text-sm">
            <input type="checkbox" className="mt-0.5 size-4 accent-warn" checked={urgent} onChange={(e) => setUrgent(e.target.checked)} />
            <span><span className="font-semibold">Urgent</span><span className="block text-muted">Production is affected or it is getting worse fast.</span></span>
          </label>

          <ErrorNote error={submit.error} />

          <div className="flex items-center gap-3">
            <button type="submit" className={button.go} disabled={submit.isPending}>
              {submit.isPending && <Spinner />}Submit report
            </button>
            <span className="text-sm text-muted">Takes 10–30 seconds. You can watch each step.</span>
          </div>
        </form>
      </Card>
    </div>
  )
}
