import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import type { Socket } from 'socket.io-client';
import { describe, it, expect, vi } from 'vitest';
import { CanSettings } from '@/components/CanSettings';

const status = { ok: true, interfaces: {
  can0: { interface: 'can0', up: true, mode: 'fd', bitrate: 500000, dbitrate: 2000000 },
  can1: { interface: 'can1', up: true, mode: 'fd', bitrate: 500000, dbitrate: 2000000 },
} };

describe('CAN bus settings', () => {
  it('reads current settings and sends the selected configuration for both interfaces', async () => {
    const emit = vi.fn((event: string, ...args: unknown[]) => {
      const callback = args[args.length - 1] as (err: null, response: unknown) => void;
      callback(null, status);
    });
    const socket = { connected: true, timeout: () => ({ emit }) } as unknown as Socket;
    render(<CanSettings socketRef={{ current: socket }} />);
    fireEvent.click(screen.getByRole('button', { name: 'CAN bus settings' }));
    await screen.findByText(/can0: UP/);
    fireEvent.change(screen.getByLabelText('Bitrate'), { target: { value: '250000' } });
    fireEvent.change(screen.getByLabelText('Data bitrate'), { target: { value: '500000' } });
    fireEvent.click(screen.getByRole('button', { name: 'Apply to both' }));
    await waitFor(() => expect(emit).toHaveBeenCalledWith('can_config_apply', { mode: 'fd', bitrate: 250000, dbitrate: 500000 }, expect.any(Function)));
  });

  it('hides data bitrate and omits it when classic CAN is selected', async () => {
    const emit = vi.fn((event: string, ...args: unknown[]) => (args[args.length - 1] as (err: null, response: unknown) => void)(null, status));
    const socket = { connected: true, timeout: () => ({ emit }) } as unknown as Socket;
    render(<CanSettings socketRef={{ current: socket }} />);
    fireEvent.click(screen.getByRole('button', { name: 'CAN bus settings' }));
    await screen.findByText(/can0: UP/);
    fireEvent.change(screen.getByLabelText('Mode'), { target: { value: 'can' } });
    expect(screen.queryByLabelText('Data bitrate')).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Apply to both' }));
    expect(emit).toHaveBeenCalledWith('can_config_apply', { mode: 'can', bitrate: 500000, dbitrate: null }, expect.any(Function));
  });
});
