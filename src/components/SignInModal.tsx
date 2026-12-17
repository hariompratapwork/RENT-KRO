import React, { useState } from 'react';
import { X, Mail, Lock, ArrowRight, Eye, EyeOff, ShieldCheck, KeyRound } from 'lucide-react';
import { AuthUser, Campus } from '../types';
import { forgotPassword, loginStudent, resetPassword } from '../api/client';

interface SignInModalProps {
  isOpen: boolean;
  onClose: () => void;
  currentCampus?: Campus;
  onAuthSuccess: (user: AuthUser) => void;
  onSwitchToRegister: () => void;
}

export const SignInModal: React.FC<SignInModalProps> = ({
  isOpen,
  onClose,
  onAuthSuccess,
  onSwitchToRegister,
}) => {
  if (!isOpen) return null;

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [errors, setErrors] = useState<{ email?: string; password?: string; general?: string }>({});
  const [forgotMode, setForgotMode] = useState(false);
  const [forgotEmail, setForgotEmail] = useState('');
  const [forgotOtpSent, setForgotOtpSent] = useState(false);
  const [resetOtp, setResetOtp] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [resetDone, setResetDone] = useState(false);
  const [forgotLoading, setForgotLoading] = useState(false);

  const validate = () => {
    const newErrors: typeof errors = {};
    if (!email.trim()) {
      newErrors.email = 'Email is required.';
    } else if (!email.toLowerCase().endsWith('.ac.in')) {
      newErrors.email = 'Only .ac.in university emails are allowed.';
    }
    if (!password) {
      newErrors.password = 'Password is required.';
    }
    setErrors(newErrors);
    return Object.keys(newErrors).length === 0;
  };

  const handleSignIn = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!validate()) return;
    setIsLoading(true);
    setErrors({});
    try {
      const data = await loginStudent(email.trim().toLowerCase(), password);
      onAuthSuccess(data.user);
      onClose();
    } catch (err: any) {
      setErrors({ general: err.message || 'Sign in failed. Please check your credentials.' });
    } finally {
      setIsLoading(false);
    }
  };

  const handleForgotPassword = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!forgotEmail.trim().toLowerCase().endsWith('.ac.in')) {
      setErrors({ email: 'Enter your .ac.in university email.' });
      return;
    }
    setForgotLoading(true);
    setErrors({});
    try {
      await forgotPassword(forgotEmail.trim().toLowerCase());
      setForgotOtpSent(true);
    } catch (err: any) {
      setErrors({ general: err.message || 'Failed to send reset code. Please try again.' });
    } finally {
      setForgotLoading(false);
    }
  };

  const handleConfirmReset = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!resetOtp.trim() || !newPassword) {
      setErrors({ general: 'Enter the 6-digit OTP and your new password.' });
      return;
    }
    setForgotLoading(true);
    setErrors({});
    try {
      await resetPassword(forgotEmail.trim().toLowerCase(), resetOtp.trim(), newPassword);
      setResetDone(true);
    } catch (err: any) {
      setErrors({ general: err.message || 'Failed to reset password.' });
    } finally {
      setForgotLoading(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-4 bg-black/85 backdrop-blur-md">
      <div className="relative w-full max-w-md bg-[#0F141C] border border-white/10 rounded-3xl shadow-2xl overflow-hidden">
        <button
          onClick={onClose}
          className="absolute top-4 right-4 p-2 rounded-full bg-white/5 border border-white/10 text-slate-400 hover:text-white cursor-pointer z-10 transition-colors"
        >
          <X className="w-4 h-4" />
        </button>

        <div className="p-6 sm:p-8 space-y-6">
          <div className="text-center space-y-2">
            <div className="w-12 h-12 rounded-2xl bg-[#C8FF00]/10 border border-[#C8FF00]/30 flex items-center justify-center mx-auto">
              <span className="font-extrabold text-2xl text-[#C8FF00]">R</span>
            </div>
            <h2 className="text-2xl font-extrabold text-white">
              {forgotMode ? 'Reset Password' : 'Sign In to RENTOZI'}
            </h2>
            <p className="text-xs text-slate-400">
              {forgotMode
                ? 'Verify your .ac.in email OTP to set a new password.'
                : 'Use your verified university .ac.in email and password.'}
            </p>
          </div>

          {forgotMode ? (
            resetDone ? (
              <div className="py-4 text-center space-y-3">
                <div className="w-12 h-12 rounded-full bg-emerald-500/20 border border-emerald-500/40 flex items-center justify-center mx-auto">
                  <ShieldCheck className="w-6 h-6 text-emerald-400" />
                </div>
                <p className="text-sm font-semibold text-white">Password Updated!</p>
                <p className="text-xs text-slate-400">
                  Your password has been reset. You can now sign in with your new password.
                </p>
                <button
                  onClick={() => {
                    setForgotMode(false);
                    setForgotOtpSent(false);
                    setResetDone(false);
                    setResetOtp('');
                    setNewPassword('');
                    setErrors({});
                  }}
                  className="mt-2 w-full py-3 rounded-xl bg-[#C8FF00] text-black font-extrabold text-xs hover:bg-[#d6ff33] transition-all cursor-pointer"
                >
                  Back to Sign In
                </button>
              </div>
            ) : forgotOtpSent ? (
              <form onSubmit={handleConfirmReset} className="space-y-4">
                <div>
                  <label className="block text-[11px] uppercase font-bold text-slate-300 mb-1.5">
                    6-Digit OTP Code
                  </label>
                  <div className="relative">
                    <KeyRound className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
                    <input
                      type="text"
                      required
                      maxLength={6}
                      placeholder="6-digit code sent to email"
                      value={resetOtp}
                      onChange={(e) => setResetOtp(e.target.value.replace(/\D/g, ''))}
                      className="w-full pl-10 pr-4 py-3 rounded-xl bg-white/5 border border-white/10 focus:border-[#C8FF00] text-xs text-white font-mono placeholder-slate-500 focus:outline-none"
                    />
                  </div>
                </div>
                <div>
                  <label className="block text-[11px] uppercase font-bold text-slate-300 mb-1.5">
                    New Password
                  </label>
                  <div className="relative">
                    <Lock className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
                    <input
                      type="password"
                      required
                      placeholder="Min 8 chars, strong password"
                      value={newPassword}
                      onChange={(e) => setNewPassword(e.target.value)}
                      className="w-full pl-10 pr-4 py-3 rounded-xl bg-white/5 border border-white/10 focus:border-[#C8FF00] text-xs text-white placeholder-slate-500 focus:outline-none"
                    />
                  </div>
                </div>
                {errors.general && (
                  <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-[11px] text-rose-400 font-semibold">
                    {errors.general}
                  </div>
                )}
                <button
                  type="submit"
                  disabled={forgotLoading}
                  className="w-full py-3.5 rounded-xl bg-[#C8FF00] text-black font-extrabold text-xs hover:bg-[#d6ff33] transition-all cursor-pointer flex items-center justify-center gap-2 disabled:opacity-50"
                >
                  {forgotLoading ? (
                    <div className="w-4 h-4 rounded-full border-2 border-black border-t-transparent animate-spin" />
                  ) : (
                    <>Reset Password <ArrowRight className="w-4 h-4" /></>
                  )}
                </button>
              </form>
            ) : (
              <form onSubmit={handleForgotPassword} className="space-y-4">
                <div>
                  <label className="block text-[11px] uppercase font-bold text-slate-300 mb-1.5">
                    University Email (.ac.in)
                  </label>
                  <div className="relative">
                    <Mail className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
                    <input
                      type="email"
                      required
                      placeholder="student@marwadi.ac.in"
                      value={forgotEmail}
                      onChange={(e) => {
                        setForgotEmail(e.target.value);
                        setErrors({});
                      }}
                      className="w-full pl-10 pr-4 py-3 rounded-xl bg-white/5 border border-white/10 focus:border-[#C8FF00] text-xs text-white placeholder-slate-500 focus:outline-none transition-colors"
                    />
                  </div>
                  {errors.email && <p className="text-[11px] text-rose-400 font-semibold mt-1.5">{errors.email}</p>}
                </div>

                {errors.general && (
                  <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-[11px] text-rose-400 font-semibold">
                    {errors.general}
                  </div>
                )}

                <button
                  type="submit"
                  disabled={forgotLoading}
                  className="w-full py-3.5 rounded-xl bg-[#C8FF00] text-black font-extrabold text-xs hover:bg-[#d6ff33] transition-all cursor-pointer flex items-center justify-center gap-2 active:scale-95 disabled:opacity-50"
                >
                  {forgotLoading ? (
                    <div className="w-4 h-4 rounded-full border-2 border-black border-t-transparent animate-spin" />
                  ) : (
                    <>Send Verification Code <ArrowRight className="w-4 h-4" /></>
                  )}
                </button>

                <button
                  type="button"
                  onClick={() => { setForgotMode(false); setErrors({}); }}
                  className="w-full text-center text-xs text-slate-400 hover:text-white transition-colors cursor-pointer"
                >
                  ← Back to Sign In
                </button>
              </form>
            )
          ) : (
            <form onSubmit={handleSignIn} className="space-y-4">
              <div>
                <label className="block text-[11px] uppercase font-bold text-slate-300 mb-1.5">
                  University Email (.ac.in) *
                </label>
                <div className="relative">
                  <Mail className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
                  <input
                    type="email"
                    required
                    placeholder="student@marwadi.ac.in"
                    value={email}
                    onChange={(e) => {
                      setEmail(e.target.value);
                      setErrors((prev) => ({ ...prev, email: undefined, general: undefined }));
                    }}
                    className={`w-full pl-10 pr-4 py-3 rounded-xl bg-white/5 border text-xs text-white placeholder-slate-500 focus:outline-none transition-colors ${
                      errors.email ? 'border-rose-500' : 'border-white/10 focus:border-[#C8FF00]'
                    }`}
                  />
                </div>
                {errors.email && <p className="text-[11px] text-rose-400 font-semibold mt-1.5">{errors.email}</p>}
              </div>

              <div>
                <label className="block text-[11px] uppercase font-bold text-slate-300 mb-1.5">
                  Password *
                </label>
                <div className="relative">
                  <Lock className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
                  <input
                    type={showPassword ? 'text' : 'password'}
                    required
                    placeholder="Your password"
                    value={password}
                    onChange={(e) => {
                      setPassword(e.target.value);
                      setErrors((prev) => ({ ...prev, password: undefined, general: undefined }));
                    }}
                    className={`w-full pl-10 pr-11 py-3 rounded-xl bg-white/5 border text-xs text-white placeholder-slate-500 focus:outline-none transition-colors ${
                      errors.password ? 'border-rose-500' : 'border-white/10 focus:border-[#C8FF00]'
                    }`}
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword(!showPassword)}
                    className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 hover:text-white cursor-pointer transition-colors"
                  >
                    {showPassword ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                  </button>
                </div>
                {errors.password && <p className="text-[11px] text-rose-400 font-semibold mt-1.5">{errors.password}</p>}
              </div>

              <div className="flex justify-end">
                <button
                  type="button"
                  onClick={() => { setForgotMode(true); setErrors({}); }}
                  className="text-[11px] text-[#C8FF00] hover:underline cursor-pointer font-semibold"
                >
                  Forgot Password?
                </button>
              </div>

              {errors.general && (
                <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-[11px] text-rose-400 font-semibold">
                  {errors.general}
                </div>
              )}

              <button
                type="submit"
                disabled={isLoading}
                className="w-full py-3.5 rounded-xl bg-[#C8FF00] text-black font-extrabold text-xs hover:bg-[#d6ff33] transition-all cursor-pointer flex items-center justify-center gap-2 active:scale-95 disabled:opacity-50"
              >
                {isLoading ? (
                  <div className="w-4 h-4 rounded-full border-2 border-black border-t-transparent animate-spin" />
                ) : (
                  <>Sign In <ArrowRight className="w-4 h-4" /></>
                )}
              </button>

              <p className="text-center text-xs text-slate-400">
                Don't have an account?{' '}
                <button
                  type="button"
                  onClick={() => { onClose(); onSwitchToRegister(); }}
                  className="text-[#C8FF00] font-bold hover:underline cursor-pointer"
                >
                  Register
                </button>
              </p>
            </form>
          )}
        </div>
      </div>
    </div>
  );
};
