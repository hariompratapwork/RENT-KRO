import React, { useState } from 'react';
import {
  X,
  ShieldCheck,
  CreditCard,
  ArrowRight,
  CheckCircle2,
  Lock,
  Clock,
  Info,
  AlertTriangle,
  RefreshCw,
  AlertCircle,
} from 'lucide-react';
import { PaymentRecord, PaymentStatus, RentalItem, RentalOrder } from '../types';
import {
  createOrder,
  createRazorpayOrder,
  getPaymentDetail,
  verifyRazorpayPayment,
} from '../api/client';

declare global {
  interface Window {
    Razorpay?: any;
  }
}

interface PaymentModalProps {
  isOpen: boolean;
  onClose: () => void;
  item: RentalItem | null;
  durationMode: 'HOURLY' | 'DAILY';
  durationValue: number;
  startDate: string;
  endDate: string;
  renterName: string;
  renterEmail: string;
  renterCampus: string;
  onPaymentComplete: (newOrder: RentalOrder) => void;
}

function loadRazorpayCheckoutSdk(): Promise<boolean> {
  if (typeof window !== 'undefined' && typeof window.Razorpay === 'function') {
    return Promise.resolve(true);
  }
  return new Promise((resolve) => {
    const script = document.createElement('script');
    script.src = 'https://checkout.razorpay.com/v1/checkout.js';
    script.async = true;
    script.onload = () => resolve(typeof window.Razorpay === 'function');
    script.onerror = () => resolve(false);
    document.body.appendChild(script);
  });
}

function getPaymentStatusBadge(status?: PaymentStatus | string) {
  switch (status) {
    case 'CAPTURED':
      return { label: 'CAPTURED', cls: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30' };
    case 'AUTHORIZED':
      return { label: 'AUTHORIZED', cls: 'bg-cyan-500/15 text-cyan-300 border-cyan-500/30' };
    case 'FAILED':
      return { label: 'FAILED', cls: 'bg-rose-500/15 text-rose-300 border-rose-500/30' };
    case 'REFUND_PENDING':
      return { label: 'REFUND PENDING', cls: 'bg-purple-500/15 text-purple-300 border-purple-500/30' };
    case 'PARTIALLY_REFUNDED':
    case 'REFUNDED':
      return { label: 'REFUNDED', cls: 'bg-amber-500/15 text-amber-300 border-amber-500/30' };
    case 'DISPUTED':
      return { label: 'DISPUTED', cls: 'bg-rose-500/15 text-rose-300 border-rose-500/30' };
    default:
      return { label: 'PENDING', cls: 'bg-amber-500/15 text-amber-300 border-amber-500/30' };
  }
}

export const PaymentModal: React.FC<PaymentModalProps> = ({
  isOpen,
  onClose,
  item,
  durationMode,
  durationValue,
  startDate,
  endDate,
  renterName,
  renterEmail,
  renterCampus,
  onPaymentComplete,
}) => {
  if (!isOpen || !item) return null;

  const [createdOrder, setCreatedOrder] = useState<RentalOrder | null>(null);
  const [paymentRecord, setPaymentRecord] = useState<PaymentRecord | null>(null);
  const [stage, setStage] = useState<'READY' | 'CREATING_ORDER' | 'AWAITING_CHECKOUT' | 'VERIFYING' | 'AUTHORIZED' | 'CAPTURED' | 'FAILED'>('READY');
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  // Server-calculated values are used once order/payment order returns from backend;
  // initial UI estimate is display-only and never trusted by the server.
  const estimatedRentalFee =
    durationMode === 'HOURLY'
      ? Math.max(1, Math.round((item.pricePerDay / 8) * durationValue))
      : item.pricePerDay * durationValue;
  const estimatedDeposit = item.securityDeposit;

  const displayRentalFee = paymentRecord?.rentalFeeInr ?? createdOrder?.payment?.rentalFee ?? estimatedRentalFee;
  const displayPlatformFee = paymentRecord?.platformFeeInr ?? createdOrder?.payment?.platformFee ?? 0;
  const displayDeposit = paymentRecord?.securityDepositInr ?? createdOrder?.payment?.securityDeposit ?? estimatedDeposit;
  const displayTotal = paymentRecord?.amountInr ?? createdOrder?.payment?.totalPaid ?? (displayRentalFee + displayPlatformFee + displayDeposit);
  const commissionRate = createdOrder?.commissionRate ?? 5;
  const commissionAmount = paymentRecord?.commissionInr ?? createdOrder?.commissionAmount ?? Math.round((displayRentalFee * commissionRate) / 100);

  const badge = getPaymentStatusBadge(paymentRecord?.status || createdOrder?.paymentStatus || 'PENDING');

  const handleStartRazorpayCheckout = async () => {
    setErrorMessage(null);
    setStage('CREATING_ORDER');

    try {
      // 1. Ensure authoritative server RentalOrder exists (DB availability + server pricing)
      let activeOrder = createdOrder;
      if (!activeOrder) {
        activeOrder = await createOrder({
          itemId: item.id,
          durationMode,
          durationValue,
          startDate,
          endDate,
          paymentMethod: 'RAZORPAY',
        });
        setCreatedOrder(activeOrder);
      }

      // 2. Ask backend to create the Razorpay Order using DB pricing (paise)
      const gwOrderResp = await createRazorpayOrder(activeOrder.orderId);
      setCreatedOrder(gwOrderResp.order);
      setPaymentRecord(gwOrderResp.payment);

      // 3. Load Razorpay Checkout SDK dynamically if needed
      const sdkLoaded = await loadRazorpayCheckoutSdk();
      if (!sdkLoaded || typeof window.Razorpay !== 'function') {
        setStage('FAILED');
        setErrorMessage('Razorpay Checkout script failed to load. Please check your network connection and retry.');
        return;
      }

      setStage('AWAITING_CHECKOUT');

      const options = {
        key: gwOrderResp.razorpay.keyId,
        amount: gwOrderResp.razorpay.amount,
        currency: gwOrderResp.razorpay.currency,
        name: gwOrderResp.razorpay.name || 'RENTOZI',
        description: gwOrderResp.razorpay.description,
        order_id: gwOrderResp.razorpay.orderId,
        prefill: {
          name: gwOrderResp.razorpay.prefill?.name || renterName,
          email: gwOrderResp.razorpay.prefill?.email || renterEmail,
        },
        notes: {
          rental_order_id: activeOrder.orderId,
          campus: renterCampus || item.campus,
          mode: gwOrderResp.razorpay.mode,
        },
        theme: { color: '#C8FF00' },
        modal: {
          ondismiss: () => {
            setStage((prev) => (prev === 'AWAITING_CHECKOUT' ? 'READY' : prev));
          },
        },
        handler: async (checkoutResult: {
          razorpay_order_id: string;
          razorpay_payment_id: string;
          razorpay_signature: string;
        }) => {
          // Never mark success on client callback alone — verify signature & gateway status on Django backend
          setStage('VERIFYING');
          setErrorMessage(null);
          try {
            const verifyRes = await verifyRazorpayPayment({
              razorpay_order_id: checkoutResult.razorpay_order_id,
              razorpay_payment_id: checkoutResult.razorpay_payment_id,
              razorpay_signature: checkoutResult.razorpay_signature,
            });
            setPaymentRecord(verifyRes.payment);
            setCreatedOrder(verifyRes.order);

            if (verifyRes.payment.status === 'CAPTURED') {
              setStage('CAPTURED');
              onPaymentComplete(verifyRes.order);
            } else if (verifyRes.payment.status === 'AUTHORIZED') {
              setStage('AUTHORIZED');
            } else {
              setStage('FAILED');
              setErrorMessage(verifyRes.message || 'Payment was not captured by Razorpay.');
            }
          } catch (verifyErr: any) {
            setStage('FAILED');
            setErrorMessage(
              verifyErr?.message || 'Backend payment signature verification failed. Order has not been marked paid.'
            );
          }
        },
      };

      const rzp = new window.Razorpay(options);
      rzp.on('payment.failed', (failureEvt: any) => {
        const desc =
          failureEvt?.error?.description ||
          failureEvt?.error?.reason ||
          'Razorpay Test payment failed or was declined.';
        setStage('FAILED');
        setErrorMessage(desc);
      });
      rzp.open();
    } catch (err: any) {
      setStage('FAILED');
      setErrorMessage(
        err?.message ||
          'Unable to connect to the payment backend or Razorpay test configuration. Please retry.'
      );
    }
  };

  const handleRefreshPaymentStatus = async () => {
    if (!paymentRecord?.id) return;
    setErrorMessage(null);
    try {
      const latest = await getPaymentDetail(paymentRecord.id);
      setPaymentRecord(latest);
      if (latest.status === 'CAPTURED' && createdOrder) {
        const updatedOrder: RentalOrder = {
          ...createdOrder,
          paymentStatus: 'CAPTURED',
          status: createdOrder.status === 'AWAITING_PAYMENT' ? 'READY_FOR_PICKUP' : createdOrder.status,
          latestPayment: latest,
        };
        setStage('CAPTURED');
        onPaymentComplete(updatedOrder);
      }
    } catch (err: any) {
      setErrorMessage(err?.message || 'Could not fetch latest payment status.');
    }
  };

  const isBusy = stage === 'CREATING_ORDER' || stage === 'VERIFYING';

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-4 bg-black/85 backdrop-blur-md overflow-y-auto">
      <div className="relative w-full max-w-lg bg-[#0F141C] border border-white/15 rounded-3xl shadow-glow-lg overflow-hidden p-6 sm:p-8 space-y-5 max-h-[92vh] overflow-y-auto flex flex-col">
        {/* CLOSE BUTTON */}
        <button
          onClick={onClose}
          disabled={isBusy}
          className="absolute top-4 right-4 p-2 rounded-full bg-white/5 border border-white/10 text-slate-300 hover:text-white cursor-pointer transition-colors disabled:opacity-50"
        >
          <X className="w-4 h-4" />
        </button>

        {/* HEADER */}
        <div className="flex items-center justify-between gap-3 pr-8">
          <div className="flex items-center gap-3">
            <div className="p-2.5 rounded-2xl bg-[#C8FF00]/10 text-[#C8FF00] border border-[#C8FF00]/30">
              <Lock className="w-5 h-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-xl font-extrabold text-white">Razorpay Checkout</h2>
                <span className="px-2 py-0.5 rounded-full text-[10px] font-extrabold uppercase bg-amber-500/15 text-amber-300 border border-amber-500/30">
                  {paymentRecord?.mode === 'live' ? 'Live' : 'Test Mode'}
                </span>
              </div>
              <p className="text-xs text-slate-400">Server-verified rental & refundable deposit checkout</p>
            </div>
          </div>

          <span className={`px-2.5 py-1 rounded-full text-[10px] font-extrabold uppercase border ${badge.cls}`}>
            {badge.label}
          </span>
        </div>

        {/* ITEM & OWNER SUMMARY */}
        <div className="p-4 rounded-2xl bg-white/5 border border-white/10 flex items-center gap-3.5">
          <img
            src={item.imageUrl}
            alt={item.title}
            className="w-14 h-14 rounded-xl object-contain bg-black/40 p-1 border border-white/10 shrink-0"
          />
          <div className="flex-1 min-w-0">
            <h3 className="text-sm font-bold text-white truncate">{item.title}</h3>
            <p className="text-xs text-slate-400">
              {durationValue} {durationMode === 'HOURLY' ? 'Hours' : 'Days'} • {startDate} to {endDate}
            </p>
            <div className="flex items-center gap-1.5 mt-1 text-[11px] text-slate-300">
              <span className="text-slate-400">Owner:</span>
              <strong className="text-white">{item.owner.name}</strong>
              <span className="text-slate-500">•</span>
              <span className="text-[#C8FF00] font-medium">{item.owner.hostelOrDept}</span>
            </div>
          </div>
        </div>

        {/* AUTHORITATIVE CHECKOUT BREAKDOWN */}
        <div className="p-4 rounded-2xl bg-black/40 border border-white/10 space-y-2.5 text-xs">
          <div className="flex justify-between text-slate-300">
            <span>Rental Fee ({durationValue} {durationMode === 'HOURLY' ? 'hrs' : 'days'})</span>
            <span className="font-semibold text-white">₹{displayRentalFee}</span>
          </div>

          {displayPlatformFee > 0 && (
            <div className="flex justify-between text-slate-300">
              <span>Platform Service Fee</span>
              <span className="font-semibold text-white">₹{displayPlatformFee}</span>
            </div>
          )}

          <div className="flex justify-between text-slate-300">
            <div>
              <span className="font-medium">Refundable Security Deposit</span>
              <span className="block text-[10px] text-[#C8FF00]">Tracked separately • Refundable via Razorpay after return</span>
            </div>
            <span className="font-semibold text-white">₹{displayDeposit}</span>
          </div>

          <div className="pt-2 border-t border-white/5 flex justify-between text-slate-400 text-[11px]">
            <div className="flex items-center gap-1">
              <Info className="w-3 h-3 text-slate-400" />
              <span>Owner Platform Fee Record ({commissionRate}% on rental fee)</span>
            </div>
            <span className="text-slate-400">
              ₹{commissionAmount} <span className="text-[10px] text-slate-500">(Excluded from deposit)</span>
            </span>
          </div>

          <div className="pt-3 border-t border-white/10 flex justify-between items-baseline font-extrabold text-base text-white">
            <div>
              <span>Total Payable via Razorpay</span>
              <span className="block text-[10px] font-normal text-slate-400">
                Server-computed using database rates & availability lock
              </span>
            </div>
            <span className="text-[#C8FF00] text-xl font-mono">₹{displayTotal}</span>
          </div>
        </div>

        {/* AUTHORIZED AWAITING CAPTURE BANNER */}
        {stage === 'AUTHORIZED' && (
          <div className="p-4 rounded-2xl bg-cyan-500/10 border border-cyan-500/30 text-cyan-200 space-y-2.5 text-xs">
            <div className="flex items-center gap-2 font-bold text-cyan-300">
              <Clock className="w-4 h-4" />
              <span>Payment Authorized — Awaiting Capture Confirmation</span>
            </div>
            <p className="text-slate-300 leading-relaxed">
              Razorpay reported status <code className="text-white">AUTHORIZED</code> for order{' '}
              <span className="font-mono text-white">{createdOrder?.orderId}</span>. Handover remains locked until capture webhook confirmation completes.
            </p>
            <button
              type="button"
              onClick={handleRefreshPaymentStatus}
              className="px-3.5 py-2 rounded-xl bg-cyan-500/20 border border-cyan-500/40 text-cyan-200 font-bold hover:bg-cyan-500/30 inline-flex items-center gap-1.5 cursor-pointer"
            >
              <RefreshCw className="w-3.5 h-3.5" />
              <span>Check Captured Status</span>
            </button>
          </div>
        )}

        {/* ERROR / FAILED PAYMENT BANNER */}
        {errorMessage && (
          <div className="p-4 rounded-2xl bg-rose-500/10 border border-rose-500/30 text-rose-200 space-y-2 text-xs">
            <div className="flex items-center gap-2 text-rose-300 font-bold">
              <AlertCircle className="w-4 h-4 shrink-0" />
              <span>{stage === 'FAILED' ? 'Payment Not Completed' : 'Notice'}</span>
            </div>
            <p className="leading-relaxed">{errorMessage}</p>
          </div>
        )}

        {/* POLICY NOTICE */}
        <div className="p-3.5 rounded-xl bg-white/5 border border-white/10 flex items-start gap-2.5 text-[11px] text-slate-300 leading-relaxed">
          <ShieldCheck className="w-4 h-4 text-[#C8FF00] shrink-0 mt-0.5" />
          <span>
            <strong>Payment & Deposit Policy:</strong> Final order amount is calculated on the Django server in paise. Signature & payment capture are verified server-side before pickup is unlocked. Seller split settlement (Razorpay Route) remains inactive pending provider approval.
          </span>
        </div>

        {/* PRIMARY CHECKOUT CTA */}
        <button
          type="button"
          onClick={handleStartRazorpayCheckout}
          disabled={isBusy || stage === 'AUTHORIZED' || stage === 'CAPTURED'}
          className="w-full py-4 px-6 rounded-2xl bg-[#C8FF00] text-black font-extrabold text-sm flex items-center justify-center gap-2 hover:bg-[#d6ff33] shadow-[0_0_24px_rgba(200,255,0,0.25)] transition-all duration-200 cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed active:scale-95"
        >
          {stage === 'CREATING_ORDER' ? (
            <div className="flex items-center gap-2">
              <div className="w-4 h-4 rounded-full border-2 border-black border-t-transparent animate-spin" />
              <span>Creating Server Order...</span>
            </div>
          ) : stage === 'VERIFYING' ? (
            <div className="flex items-center gap-2">
              <div className="w-4 h-4 rounded-full border-2 border-black border-t-transparent animate-spin" />
              <span>Verifying Signature with Razorpay...</span>
            </div>
          ) : stage === 'FAILED' ? (
            <>
              <RefreshCw className="w-4 h-4" />
              <span>Retry Razorpay Test Checkout (₹{displayTotal})</span>
            </>
          ) : stage === 'AWAITING_CHECKOUT' ? (
            <>
              <CreditCard className="w-4 h-4" />
              <span>Re-open Razorpay Checkout (₹{displayTotal})</span>
            </>
          ) : (
            <>
              <CreditCard className="w-4 h-4" />
              <span>Pay ₹{displayTotal} via Razorpay (Test Mode)</span>
              <ArrowRight className="w-4 h-4 ml-1" />
            </>
          )}
        </button>

        {createdOrder && (
          <div className="text-[10px] text-slate-400 text-center font-mono">
            Order: {createdOrder.orderId} {paymentRecord?.razorpayOrderId ? `• Gateway Order: ${paymentRecord.razorpayOrderId}` : ''}
          </div>
        )}
      </div>
    </div>
  );
};
