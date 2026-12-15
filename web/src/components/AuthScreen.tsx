/**
 * Authentication Screen - emailed sign-in link or passkey
 */

import React, { useEffect, useState } from 'react';
import { passkeysSupported } from '../auth/passkeys';
import { useAuth } from '../context/AuthContext';
import { Icon } from './brand/Icon';
import { Wordmark } from './brand/BrandMark';
import './AuthScreen.css';

interface AuthScreenProps {
  onBack?: () => void;
}

export function AuthScreen({ onBack }: AuthScreenProps): React.ReactElement {
  const { requestMagicLink, signInWithPasskey } = useAuth();
  const [canUsePasskey, setCanUsePasskey] = useState(false);
  useEffect(() => setCanUsePasskey(passkeysSupported()), []);

  const [email, setEmail] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const clearMessages = (): void => {
    setError(null);
    setSuccess(null);
  };

  const handleSubmit = async (e: React.FormEvent): Promise<void> => {
    e.preventDefault();
    clearMessages();
    setLoading(true);

    try {
      if (!email.trim()) {
        setError('Email is required');
        setLoading(false);
        return;
      }

      const result = await requestMagicLink(email);
      if (result.success) {
        setSuccess('Check your email for a sign-in link');
      } else {
        setError(result.error ?? 'Failed to send magic link');
      }
    } catch {
      setError('An unexpected error occurred');
    } finally {
      setLoading(false);
    }
  };

  const handlePasskey = async (): Promise<void> => {
    clearMessages();
    setLoading(true);
    const result = await signInWithPasskey();
    setLoading(false);
    if (!result.success && !result.canceled) setError(result.error ?? 'Passkey sign-in failed');
  };

  const handleEmailChange = (e: React.ChangeEvent<HTMLInputElement>): void => {
    setEmail(e.target.value);
    clearMessages();
  };

  return (
    <div className="auth-screen">
      <div className="auth-card">
        {onBack && (
          <button className="btn-link auth-back" onClick={onBack} type="button">
            <Icon name="left" /> Home
          </button>
        )}

        <div className="auth-header">
          <Wordmark size="lg" />
          <h1 className="auth-title">Enter the studio</h1>
          <p className="auth-subtitle">We&apos;ll email you a sign-in link, or use your passkey.</p>
        </div>

        <form className="auth-form" onSubmit={handleSubmit}>
          <label htmlFor="email" className="mono-label">
            email
          </label>
          <input
            id="email"
            type="email"
            value={email}
            onChange={handleEmailChange}
            placeholder="you@example.com"
            autoComplete="email"
            disabled={loading}
            required
          />

          {error && (
            <div className="auth-message is-error" role="alert">
              {error}
            </div>
          )}
          {success && (
            <div className="auth-message is-success" role="status">
              {success}
            </div>
          )}

          <button type="submit" className="btn btn-primary auth-submit" disabled={loading}>
            {loading ? <span className="spinner spinner-sm" /> : 'Send sign-in link'}
          </button>
          {canUsePasskey && (
            <button
              type="button"
              className="btn btn-ghost auth-submit"
              data-testid="auth-passkey-button"
              disabled={loading}
              onClick={() => void handlePasskey()}
            >
              Sign in with passkey
            </button>
          )}
        </form>

        <p className="auth-note">Sign-in is provided by the private Fenton identity service.</p>
      </div>
    </div>
  );
}
