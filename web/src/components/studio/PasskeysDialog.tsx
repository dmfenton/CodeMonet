/**
 * The signed-in person's passkeys: add one, list them, remove one. A passkey is
 * shared by every Fenton app (relying party dmfenton.net), so one added in Chef
 * shows up here too.
 */

import React, { useCallback, useEffect, useRef, useState } from 'react';
import type { PasskeySummary } from '@code-monet/shared';
import { useAuth } from '../../context/AuthContext';
import { useDialogFocus } from '../../hooks/useDialogFocus';

interface PasskeysDialogProps {
  onClose: () => void;
}

export function PasskeysDialog({ onClose }: PasskeysDialogProps): React.ReactElement {
  const { addPasskey, listPasskeys, removePasskey } = useAuth();
  const [passkeys, setPasskeys] = useState<PasskeySummary[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const dialogRef = useRef<HTMLDivElement>(null);
  const addRef = useRef<HTMLButtonElement>(null);
  useDialogFocus(dialogRef, onClose, addRef);

  const reload = useCallback(async (): Promise<void> => {
    const listed = await listPasskeys();
    if (listed === null) setMessage('Could not load your passkeys');
    setPasskeys(listed ?? []);
  }, [listPasskeys]);

  useEffect(() => {
    void reload();
  }, [reload]);

  const add = async (): Promise<void> => {
    setBusy(true);
    setMessage(null);
    const result = await addPasskey();
    if (result.success) setMessage('Passkey added.');
    else if (!result.canceled) setMessage(result.error ?? 'Could not add a passkey');
    await reload();
    setBusy(false);
  };

  const remove = async (id: string): Promise<void> => {
    setBusy(true);
    setMessage((await removePasskey(id)) ? null : 'Could not remove the passkey');
    await reload();
    setBusy(false);
  };

  return (
    <div className="dialog-backdrop" onClick={onClose}>
      <div
        ref={dialogRef}
        className="dialog passkeys"
        role="dialog"
        aria-modal="true"
        aria-labelledby="passkeys-title"
        onClick={(e) => e.stopPropagation()}
      >
        <h2 id="passkeys-title">Passkeys</h2>
        <p className="dialog-hint">
          A passkey signs you in to Code Monet and the other Fenton apps without an email link.
        </p>
        {message && (
          <p className="dialog-hint" role="status">
            {message}
          </p>
        )}
        <ul className="passkey-list" aria-busy={passkeys === null}>
          {passkeys?.length === 0 && <li className="dialog-hint">None yet</li>}
          {passkeys?.map((passkey) => (
            <li key={passkey.id} className="passkey-row">
              <span>
                Added {passkey.created_at.slice(0, 10)} from {passkey.created_by_client}
                {passkey.last_used_at && ` · last used ${passkey.last_used_at.slice(0, 10)}`}
              </span>
              <button
                type="button"
                className="btn btn-ghost"
                disabled={busy}
                onClick={() => void remove(passkey.id)}
              >
                Remove
              </button>
            </li>
          ))}
        </ul>
        <div className="dialog-actions">
          <button type="button" className="btn btn-ghost" onClick={onClose}>
            Done
          </button>
          <button
            ref={addRef}
            type="button"
            className="btn btn-primary"
            disabled={busy}
            onClick={() => void add()}
          >
            Add a passkey
          </button>
        </div>
      </div>
    </div>
  );
}
