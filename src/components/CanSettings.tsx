import { useCallback, useEffect, useState } from 'react';
import type { RefObject } from 'react';
import type { Socket } from 'socket.io-client';
import { Settings2 } from 'lucide-react';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';

interface ChannelState {
  interface: string;
  up?: boolean;
  mode?: 'can' | 'fd';
  bitrate?: number;
  dbitrate?: number;
  error?: string;
}
interface Result {
  ok: boolean;
  error?: string;
  rollback_errors?: Record<string, string>;
  interfaces?: Record<string, ChannelState>;
}

export function CanSettings({ socketRef }: { socketRef: RefObject<Socket | null> }) {
  const [open, setOpen] = useState(false);
  const [mode, setMode] = useState<'can' | 'fd'>('fd');
  const [bitrate, setBitrate] = useState(500000);
  const [dbitrate, setDbitrate] = useState(2000000);
  const [result, setResult] = useState<Result | null>(null);
  const [busy, setBusy] = useState(false);

  const refresh = useCallback(() => {
    const socket = socketRef.current;
    if (!socket?.connected) { setResult({ ok: false, error: 'Backend disconnected' }); return; }
    setBusy(true);
    socket.timeout(15000).emit('can_config_status', (err: Error | null, response: Result) => {
      setBusy(false);
      if (err) { setResult({ ok: false, error: 'CAN settings request timed out' }); return; }
      setResult(response);
      const a = response?.interfaces?.can0;
      const b = response?.interfaces?.can1;
      if (a && b && !a.error && !b.error && a.mode === b.mode && a.bitrate === b.bitrate && (a.mode === 'can' || a.dbitrate === b.dbitrate)) {
        if (a.mode) setMode(a.mode);
        if (a.bitrate && [125000, 250000, 500000].includes(a.bitrate)) setBitrate(a.bitrate);
        if (a.dbitrate && [500000, 2000000].includes(a.dbitrate)) setDbitrate(a.dbitrate);
      }
    });
  }, [socketRef]);
  useEffect(() => { if (open) refresh(); }, [open, refresh]);

  const apply = () => {
    const socket = socketRef.current;
    if (!socket?.connected) { setResult({ ok: false, error: 'Backend disconnected' }); return; }
    setBusy(true);
    setResult(null);
    socket.timeout(125000).emit('can_config_apply', { mode, bitrate, dbitrate: mode === 'fd' ? dbitrate : null }, (err: Error | null, response: Result) => {
      setBusy(false);
      setResult(err ? { ok: false, error: 'CAN settings request timed out; refresh to check actual state' } : response);
    });
  };
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild><button type="button" title="CAN bus settings" aria-label="CAN bus settings" className="p-1 rounded hover:bg-muted"><Settings2 className="h-3.5 w-3.5" /></button></DialogTrigger>
      <DialogContent>
        <DialogHeader><DialogTitle>CAN bus settings</DialogTitle><DialogDescription>The same settings apply to can0 and can1. Applying briefly interrupts both channels.</DialogDescription></DialogHeader>
        <div className="grid gap-3 text-sm">
          <label className="grid gap-1">Mode<select aria-label="Mode" value={mode} onChange={e => setMode(e.target.value as 'can' | 'fd')} className="bg-background border rounded p-2"><option value="can">CAN</option><option value="fd">CAN FD</option></select></label>
          <label className="grid gap-1">Bitrate<select aria-label="Bitrate" value={bitrate} onChange={e => setBitrate(Number(e.target.value))} className="bg-background border rounded p-2"><option value={125000}>125 kbit/s</option><option value={250000}>250 kbit/s</option><option value={500000}>500 kbit/s</option></select></label>
          {mode === 'fd' && <label className="grid gap-1">Data bitrate<select aria-label="Data bitrate" value={dbitrate} onChange={e => setDbitrate(Number(e.target.value))} className="bg-background border rounded p-2"><option value={500000}>500 kbit/s</option><option value={2000000}>2000 kbit/s</option></select></label>}
          <p className="text-muted-foreground">Stop cyclic transmissions and sequences before applying.</p>
          {result && <div role="status" className="rounded border p-2 space-y-1">
            {result.error && <p className="text-destructive">{result.error}</p>}
            {result.ok && result.interfaces && <p>Current interface settings:</p>}
            {result.interfaces && Object.entries(result.interfaces).map(([name, channel]) => <p key={name}>{name}: {channel.error || `${channel.up ? 'UP' : 'DOWN'} · ${channel.mode === 'fd' ? 'CAN FD' : 'CAN'} · ${channel.bitrate ? channel.bitrate / 1000 : '?'} kbit/s${channel.mode === 'fd' ? ` · data ${channel.dbitrate ? channel.dbitrate / 1000 : '?'} kbit/s` : ''}`}</p>)}
            {result.rollback_errors && Object.entries(result.rollback_errors).map(([name, error]) => <p className="text-destructive" key={name}>Rollback {name}: {error}</p>)}
          </div>}
        </div>
        <DialogFooter><Button variant="outline" disabled={busy} onClick={refresh}>Refresh</Button><Button disabled={busy} onClick={apply}>{busy ? 'Working…' : 'Apply to both'}</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
