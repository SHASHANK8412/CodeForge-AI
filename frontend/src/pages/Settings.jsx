import React, { useState } from 'react';
import { useAuth } from '../auth/useAuth';
import { changePassword, updateProfile } from '../services/auth';
import { FaUser, FaLock } from 'react-icons/fa';

const field = 'w-full max-w-md bg-slate-900 border border-slate-800 rounded-xl px-3.5 py-2 text-xs text-white focus:outline-none focus:border-cyan-500';
const button = 'px-6 py-2.5 bg-gradient-to-r from-cyan-500 to-indigo-600 hover:from-cyan-400 hover:to-indigo-500 disabled:opacity-50 text-white rounded-xl font-bold transition';

function Notice({ note }) {
  if (!note) return null;
  const tone = note.ok ? 'bg-emerald-950/60 border-emerald-500/30 text-emerald-400' : 'bg-rose-950/60 border-rose-500/30 text-rose-300';
  return <div role={note.ok ? 'status' : 'alert'} className={`p-3 border rounded-xl text-xs max-w-md ${tone}`}>{note.text}</div>;
}

export default function Settings() {
  const { user } = useAuth();
  const [tab, setTab] = useState('profile');
  const [name, setName] = useState(user?.name || '');
  const [passwords, setPasswords] = useState({ current: '', next: '', again: '' });
  const [note, setNote] = useState(null);
  const [busy, setBusy] = useState(false);

  const run = async (e, action, done) => {
    e.preventDefault();
    setBusy(true);
    setNote(null);
    try {
      await action();
      setNote({ ok: true, text: done });
    } catch (err) {
      setNote({ ok: false, text: err.message });
    } finally {
      setBusy(false);
    }
  };

  const saveProfile = (e) => run(e, () => updateProfile(name.trim()), 'Your name was saved. It appears everywhere after the next reload.');
  const savePassword = (e) => run(e, async () => {
    if (passwords.next !== passwords.again) throw new Error('The new passwords do not match.');
    await changePassword(passwords.current, passwords.next);
    setPasswords({ current: '', next: '', again: '' });
  }, 'Your password was changed.');

  const tabButton = (id, icon, label) => (
    <button
      onClick={() => { setTab(id); setNote(null); }}
      className={`w-full text-left px-3.5 py-2.5 rounded-xl font-bold transition flex items-center gap-2 ${
        tab === id ? 'bg-cyan-500/10 text-cyan-400 border border-cyan-500/20' : 'text-slate-400 hover:bg-slate-900 hover:text-slate-200'
      }`}
    >
      {icon} {label}
    </button>
  );
  const passwordInput = (key, label, autoComplete) => (
    <div>
      <label htmlFor={`pw-${key}`} className="text-slate-300 font-semibold block mb-1">{label}</label>
      <input id={`pw-${key}`} type="password" autoComplete={autoComplete} required minLength={key === 'current' ? undefined : 6}
        value={passwords[key]} onChange={(e) => setPasswords({ ...passwords, [key]: e.target.value })} className={field} />
    </div>
  );

  return (
    <div className="min-h-screen bg-[#090d16] text-slate-100 font-sans p-6 space-y-6">
      <div className="max-w-5xl mx-auto border-b border-slate-800 pb-4">
        <h1 className="text-2xl font-black text-white tracking-tight">Account Settings</h1>
        <p className="text-xs text-slate-400 mt-1">Your name and password.</p>
      </div>
      <div className="max-w-5xl mx-auto grid grid-cols-1 md:grid-cols-4 gap-6">
        <div className="space-y-1 text-xs">
          {tabButton('profile', <FaUser />, 'Profile')}
          {tabButton('security', <FaLock />, 'Password')}
        </div>
        <div className="md:col-span-3 bg-slate-950 border border-slate-800/80 rounded-2xl p-6 shadow-xl text-xs">
          {tab === 'profile' ? (
            <form onSubmit={saveProfile} className="space-y-4">
              <Notice note={note} />
              <div>
                <label htmlFor="settings-name" className="text-slate-300 font-semibold block mb-1">Name</label>
                <input id="settings-name" required value={name} onChange={(e) => setName(e.target.value)} className={field} />
              </div>
              <div>
                <label htmlFor="settings-email" className="text-slate-300 font-semibold block mb-1">Email</label>
                <input id="settings-email" value={user?.email || ''} disabled className={`${field} opacity-60 cursor-not-allowed`} />
              </div>
              {user?.created_at && <p className="text-slate-500">Account created {new Date(user.created_at).toLocaleDateString()}</p>}
              <button type="submit" disabled={busy || !name.trim()} className={button}>Save name</button>
            </form>
          ) : (
            <form onSubmit={savePassword} className="space-y-4">
              <Notice note={note} />
              {passwordInput('current', 'Current password', 'current-password')}
              {passwordInput('next', 'New password', 'new-password')}
              {passwordInput('again', 'New password again', 'new-password')}
              <button type="submit" disabled={busy} className={button}>Change password</button>
            </form>
          )}
        </div>
      </div>
    </div>
  );
}
