import {
  AdminService,
  AuthUser,
  Campus,
  CategorySummary,
  NotificationRecord,
  PaymentRecord,
  RentalItem,
  RentalOrder,
  RentalRequestRecord,
  ServiceRequest,
} from '../types';

const envObj = (import.meta as any).env || {};
const RAW_API_URL = (envObj.VITE_API_BASE_URL || '').trim().replace(/\/+$/, '');
export const IS_DEV = Boolean(envObj.DEV);

export const API_BASE_URL = RAW_API_URL || (IS_DEV ? '/api' : '');

const TOKEN_KEY = 'rentozi_token';
const REFRESH_KEY = 'rentozi_refresh';

export function getStoredToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setStoredTokens(access: string, refresh?: string) {
  try {
    localStorage.setItem(TOKEN_KEY, access);
    if (refresh) localStorage.setItem(REFRESH_KEY, refresh);
  } catch {
    // ignore storage errors
  }
}

export function clearStoredTokens() {
  try {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(REFRESH_KEY);
  } catch {
    // ignore
  }
}

/**
 * Resolve public static asset URLs so both root (/) and GitHub Pages subpath (/RENT-KRO/) load images.
 */
export function resolvePublicAsset(url?: string | null): string {
  if (!url) return '';
  if (
    url.startsWith('http://') ||
    url.startsWith('https://') ||
    url.startsWith('data:') ||
    url.startsWith('./')
  ) {
    return url;
  }
  const base = envObj.BASE_URL || './';
  const normalizedBase = base.endsWith('/') ? base : `${base}/`;
  const cleanPath = url.startsWith('/') ? url.slice(1) : url;
  return `${normalizedBase}${cleanPath}`;
}

export class ApiError extends Error {
  status: number;
  code?: string;
  data?: any;

  constructor(message: string, status: number, code?: string, data?: any) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.data = data;
  }
}

async function tryRefreshToken(): Promise<string | null> {
  if (!API_BASE_URL) return null;
  let refresh: string | null = null;
  try {
    refresh = localStorage.getItem(REFRESH_KEY);
  } catch {
    return null;
  }
  if (!refresh) return null;

  try {
    const res = await fetch(`${API_BASE_URL}/auth/refresh/`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ refresh }),
    });
    if (!res.ok) {
      clearStoredTokens();
      return null;
    }
    const data = await res.json();
    if (data.access) {
      setStoredTokens(data.access, data.refresh);
      return data.access;
    }
    return null;
  } catch {
    return null;
  }
}

function extractErrorMessage(errorData: any, statusCode: number): string {
  if (!errorData) return `Request failed (${statusCode})`;
  if (typeof errorData === 'string') return errorData;
  if (errorData.error) return errorData.error;
  if (errorData.detail) return errorData.detail;
  for (const key of Object.keys(errorData)) {
    const val = errorData[key];
    if (Array.isArray(val) && val.length > 0) return String(val[0]);
    if (typeof val === 'string') return val;
  }
  return `Request failed (${statusCode})`;
}

async function apiRequest<T>(
  endpoint: string,
  options: RequestInit = {},
  retryOn401 = true
): Promise<T> {
  if (!API_BASE_URL) {
    throw new ApiError(
      'Backend API URL is not configured (VITE_API_BASE_URL). Please deploy the Django backend and configure VITE_API_BASE_URL.',
      0,
      'BACKEND_NOT_CONFIGURED'
    );
  }

  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), 10000);
  const token = getStoredToken();

  try {
    const res = await fetch(`${API_BASE_URL}${endpoint}`, {
      ...options,
      signal: controller.signal,
      headers: {
        'Content-Type': 'application/json',
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...(options.headers || {}),
      },
    });

    clearTimeout(timeoutId);

    if (res.status === 401 && retryOn401 && token && !endpoint.startsWith('/auth/')) {
      const refreshed = await tryRefreshToken();
      if (refreshed) {
        return apiRequest<T>(endpoint, options, false);
      }
    }

    if (!res.ok) {
      const errorData = await res.json().catch(() => ({}));
      throw new ApiError(
        extractErrorMessage(errorData, res.status),
        res.status,
        errorData?.code,
        errorData
      );
    }

    if (res.status === 204) {
      return undefined as T;
    }

    return await res.json();
  } catch (err: any) {
    clearTimeout(timeoutId);
    if (err instanceof ApiError) throw err;
    if (err?.name === 'AbortError') {
      throw new ApiError('Backend request timed out. Please verify the API server is running.', 0, 'TIMEOUT');
    }
    throw new ApiError(
      'Backend service is currently unreachable. Please check your connection or server status.',
      0,
      'NETWORK_ERROR'
    );
  }
}

// ---------- Health & Public Catalog ----------

export async function getHealth(): Promise<{ status: string; database: string; timestamp?: string }> {
  return apiRequest('/health/');
}

export async function getCampuses(): Promise<Campus[]> {
  return apiRequest<Campus[]>('/campuses/');
}

export async function getCategories(): Promise<CategorySummary[]> {
  return apiRequest<CategorySummary[]>('/categories/');
}

export async function getItems(filters?: {
  category?: string;
  search?: string;
  campus?: string;
  sort?: string;
}): Promise<RentalItem[]> {
  const params = new URLSearchParams();
  if (filters?.category && filters.category !== 'All') params.append('category', filters.category);
  if (filters?.search) params.append('search', filters.search);
  if (filters?.campus) params.append('campus', filters.campus);
  if (filters?.sort) params.append('sort', filters.sort);
  const queryStr = params.toString() ? `?${params.toString()}` : '';
  return apiRequest<RentalItem[]>(`/listings/${queryStr}`);
}

export async function checkItemAvailability(
  itemId: string,
  startDate: string,
  endDate: string
): Promise<{ itemId: string; startDate: string; endDate: string; available: boolean; reason: string }> {
  const params = new URLSearchParams({ start_date: startDate, end_date: endDate });
  return apiRequest(`/listings/${encodeURIComponent(itemId)}/availability/?${params.toString()}`);
}

export async function createItem(item: Partial<RentalItem>): Promise<RentalItem> {
  const payload = {
    title: item.title,
    category: item.category,
    price_per_day: item.pricePerDay,
    security_deposit: item.securityDeposit,
    location: item.location,
    campus: item.campus,
    image_url: item.imageUrl,
    images: item.images || (item.imageUrl ? [item.imageUrl] : []),
    condition: item.condition,
    description: item.description,
    highlights: item.highlights || [],
    included_items: item.includedItems || [],
    available_now: item.availableNow ?? true,
  };
  return apiRequest<RentalItem>('/listings/', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function updateItem(itemId: string, updates: Partial<RentalItem>): Promise<RentalItem> {
  const payload: Record<string, any> = {};
  if (updates.title !== undefined) payload.title = updates.title;
  if (updates.category !== undefined) payload.category = updates.category;
  if (updates.pricePerDay !== undefined) payload.price_per_day = updates.pricePerDay;
  if (updates.securityDeposit !== undefined) payload.security_deposit = updates.securityDeposit;
  if (updates.location !== undefined) payload.location = updates.location;
  if (updates.campus !== undefined) payload.campus = updates.campus;
  if (updates.imageUrl !== undefined) payload.image_url = updates.imageUrl;
  if (updates.condition !== undefined) payload.condition = updates.condition;
  if (updates.description !== undefined) payload.description = updates.description;
  if (updates.availableNow !== undefined) payload.available_now = updates.availableNow;
  return apiRequest<RentalItem>(`/listings/${encodeURIComponent(itemId)}/`, {
    method: 'PATCH',
    body: JSON.stringify(payload),
  });
}

export async function deleteItem(itemId: string): Promise<void> {
  return apiRequest<void>(`/listings/${encodeURIComponent(itemId)}/`, {
    method: 'DELETE',
  });
}

// ---------- Favorites & Notifications ----------

export async function getFavorites(): Promise<{ savedItemIds: string[] }> {
  return apiRequest<{ savedItemIds: string[] }>('/favorites/');
}

export async function toggleFavorite(
  itemId: string
): Promise<{ saved: boolean; itemId: string; savedItemIds: string[] }> {
  return apiRequest<{ saved: boolean; itemId: string; savedItemIds: string[] }>('/favorites/', {
    method: 'POST',
    body: JSON.stringify({ itemId }),
  });
}

export async function getNotifications(unreadOnly = false): Promise<NotificationRecord[]> {
  const queryStr = unreadOnly ? '?unread=1' : '';
  return apiRequest<NotificationRecord[]>(`/notifications/${queryStr}`);
}

export async function markNotificationRead(notificationId: string): Promise<NotificationRecord> {
  return apiRequest<NotificationRecord>(`/notifications/${encodeURIComponent(notificationId)}/read/`, {
    method: 'POST',
  });
}

export async function markAllNotificationsRead(): Promise<{ markedRead: number }> {
  return apiRequest<{ markedRead: number }>('/notifications/mark-all-read/', {
    method: 'POST',
  });
}

// ---------- Authentication & Email OTP ----------

export async function registerStudent(data: {
  full_name: string;
  email: string;
  enrollment_number: string;
  gr_number: string;
  password: string;
}): Promise<{ success: boolean; message: string; email: string; verified: boolean }> {
  return apiRequest('/auth/register/', {
    method: 'POST',
    body: JSON.stringify(data),
  });
}

export async function verifyRegistrationEmail(
  email: string,
  otp: string
): Promise<{ success: boolean; access: string; refresh: string; user: AuthUser }> {
  const res = await apiRequest<{ success: boolean; access: string; refresh: string; user: AuthUser }>(
    '/auth/verify-email/',
    {
      method: 'POST',
      body: JSON.stringify({ email, otp }),
    }
  );
  if (res.access) setStoredTokens(res.access, res.refresh);
  return res;
}

export async function resendRegistrationOtp(email: string): Promise<{ success: boolean; message: string }> {
  return apiRequest('/auth/resend-otp/', {
    method: 'POST',
    body: JSON.stringify({ email }),
  });
}

export async function loginStudent(
  email: string,
  password: string
): Promise<{ success: boolean; access: string; refresh: string; user: AuthUser }> {
  const res = await apiRequest<{ success: boolean; access: string; refresh: string; user: AuthUser }>(
    '/auth/login/',
    {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    }
  );
  if (res.access) setStoredTokens(res.access, res.refresh);
  return res;
}

export async function logoutStudent(): Promise<void> {
  try {
    if (getStoredToken()) {
      await apiRequest('/auth/logout/', { method: 'POST' });
    }
  } finally {
    clearStoredTokens();
  }
}

export async function getCurrentUser(): Promise<AuthUser> {
  return apiRequest<AuthUser>('/auth/me/');
}

export async function sendOtp(email: string): Promise<{ success: boolean; message: string }> {
  return apiRequest('/auth/send-otp/', {
    method: 'POST',
    body: JSON.stringify({ email }),
  });
}

export async function verifyOtp(
  email: string,
  otp: string
): Promise<{ success: boolean; access: string; refresh: string; user: AuthUser }> {
  const res = await apiRequest<{ success: boolean; access: string; refresh: string; user: AuthUser }>(
    '/auth/verify-otp/',
    {
      method: 'POST',
      body: JSON.stringify({ email, otp }),
    }
  );
  if (res.access) setStoredTokens(res.access, res.refresh);
  return res;
}

export async function forgotPassword(email: string): Promise<{ success: boolean; message: string }> {
  return apiRequest('/auth/forgot-password/', {
    method: 'POST',
    body: JSON.stringify({ email }),
  });
}

export async function resetPassword(
  email: string,
  otp: string,
  password: string
): Promise<{ success: boolean; message: string }> {
  return apiRequest('/auth/reset-password/', {
    method: 'POST',
    body: JSON.stringify({ email, otp, password }),
  });
}

// ---------- Rental Requests & Orders ----------

export async function getRentalRequests(): Promise<RentalRequestRecord[]> {
  return apiRequest<RentalRequestRecord[]>('/requests/');
}

export async function createRentalRequest(payload: {
  itemId: string;
  durationMode: 'HOURLY' | 'DAILY';
  durationValue: number;
  startDate: string;
  endDate: string;
  pickupLocation?: string;
  notes?: string;
}): Promise<RentalRequestRecord> {
  return apiRequest<RentalRequestRecord>('/requests/', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function acceptRentalRequest(
  requestId: string
): Promise<{ success: boolean; request: RentalRequestRecord; order: RentalOrder }> {
  return apiRequest(`/requests/${encodeURIComponent(requestId)}/accept/`, { method: 'POST' });
}

export async function rejectRentalRequest(
  requestId: string,
  reason?: string
): Promise<{ success: boolean; request: RentalRequestRecord }> {
  return apiRequest(`/requests/${encodeURIComponent(requestId)}/reject/`, {
    method: 'POST',
    body: JSON.stringify({ reason }),
  });
}

export async function cancelRentalRequest(
  requestId: string
): Promise<{ success: boolean; request: RentalRequestRecord }> {
  return apiRequest(`/requests/${encodeURIComponent(requestId)}/cancel/`, { method: 'POST' });
}

export async function getOrders(): Promise<RentalOrder[]> {
  return apiRequest<RentalOrder[]>('/orders/');
}

export async function createOrder(orderPayload: any): Promise<RentalOrder> {
  return apiRequest<RentalOrder>('/orders/', {
    method: 'POST',
    body: JSON.stringify(orderPayload),
  });
}

export async function verifyPickup(
  orderId: string,
  studentIdCardUrl?: string,
  pickupCode?: string
): Promise<{ success: boolean; order: RentalOrder }> {
  return apiRequest(`/orders/${encodeURIComponent(orderId)}/verify-pickup/`, {
    method: 'POST',
    body: JSON.stringify({ studentIdCardUrl, pickupCode }),
  });
}

export async function renterPaid(
  orderId: string,
  proof?: { paymentProofUrl?: string; upiReferenceNo?: string }
): Promise<{ success: boolean; order: RentalOrder }> {
  return apiRequest(`/orders/${encodeURIComponent(orderId)}/renter-paid/`, {
    method: 'POST',
    body: JSON.stringify(proof || {}),
  });
}

export async function ownerConfirmPayment(orderId: string): Promise<{ success: boolean; order: RentalOrder }> {
  return apiRequest(`/orders/${encodeURIComponent(orderId)}/owner-confirm-payment/`, {
    method: 'POST',
  });
}

export async function ownerRejectPayment(
  orderId: string,
  reason?: string
): Promise<{ success: boolean; order: RentalOrder }> {
  return apiRequest(`/orders/${encodeURIComponent(orderId)}/owner-reject-payment/`, {
    method: 'POST',
    body: JSON.stringify({ reason }),
  });
}

export async function confirmHandover(
  orderId: string,
  roleOrChecklist?: 'RENTER' | 'OWNER' | Record<string, boolean>,
  checklistOrPhotos?: Record<string, boolean> | string[],
  maybePhotos?: string[]
): Promise<{ success: boolean; order: RentalOrder }> {
  const isRole = roleOrChecklist === 'RENTER' || roleOrChecklist === 'OWNER';
  const checklist = isRole ? (checklistOrPhotos as Record<string, boolean> | undefined) : (roleOrChecklist as Record<string, boolean> | undefined);
  const photos = isRole ? maybePhotos : (checklistOrPhotos as string[] | undefined);
  return apiRequest(`/orders/${encodeURIComponent(orderId)}/confirm-handover/`, {
    method: 'POST',
    body: JSON.stringify({ checklist, photos }),
  });
}

export async function returnGadget(
  orderId: string,
  roleOrChecklist?: 'RENTER' | 'OWNER' | Record<string, boolean>,
  checklistOrPhotos?: Record<string, boolean> | string[],
  maybePhotos?: string[]
): Promise<{ success: boolean; order: RentalOrder }> {
  const isRole = roleOrChecklist === 'RENTER' || roleOrChecklist === 'OWNER';
  const checklist = isRole ? (checklistOrPhotos as Record<string, boolean> | undefined) : (roleOrChecklist as Record<string, boolean> | undefined);
  const photos = isRole ? maybePhotos : (checklistOrPhotos as string[] | undefined);
  return apiRequest(`/orders/${encodeURIComponent(orderId)}/return-gadget/`, {
    method: 'POST',
    body: JSON.stringify({ checklist, photos }),
  });
}

export async function returnDepositOwner(orderId: string): Promise<{ success: boolean; order: RentalOrder }> {
  return apiRequest(`/orders/${encodeURIComponent(orderId)}/return-deposit-owner/`, {
    method: 'POST',
  });
}

export async function confirmDepositRenter(orderId: string): Promise<{ success: boolean; order: RentalOrder }> {
  return apiRequest(`/orders/${encodeURIComponent(orderId)}/confirm-deposit-renter/`, {
    method: 'POST',
  });
}

export async function reportProblem(
  orderId: string,
  reason: string,
  disputedBy?: string
): Promise<{ success: boolean; order: RentalOrder }> {
  return apiRequest(`/orders/${encodeURIComponent(orderId)}/report-problem/`, {
    method: 'POST',
    body: JSON.stringify({ reason, disputedBy }),
  });
}

// ---------- Razorpay Payment Gateway Endpoints ----------

export interface CreateRazorpayOrderResponse {
  success: boolean;
  payment: PaymentRecord;
  order: RentalOrder;
  razorpay: {
    keyId: string;
    orderId: string;
    amount: number;
    currency: string;
    mode: 'test' | 'live';
    name: string;
    description: string;
    prefill: {
      name: string;
      email: string;
    };
  };
}

export async function createRazorpayOrder(orderId: string): Promise<CreateRazorpayOrderResponse> {
  return apiRequest<CreateRazorpayOrderResponse>('/payments/create-order/', {
    method: 'POST',
    body: JSON.stringify({ orderId }),
  });
}

export async function verifyRazorpayPayment(payload: {
  razorpay_order_id: string;
  razorpay_payment_id: string;
  razorpay_signature: string;
}): Promise<{
  success: boolean;
  captured?: boolean;
  message: string;
  payment: PaymentRecord;
  order: RentalOrder;
}> {
  return apiRequest('/payments/verify/', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function getPaymentHistory(): Promise<PaymentRecord[]> {
  return apiRequest<PaymentRecord[]>('/payments/');
}

export async function getPaymentDetail(paymentId: string): Promise<PaymentRecord> {
  return apiRequest<PaymentRecord>(`/payments/${encodeURIComponent(paymentId)}/`);
}

export async function refundPayment(payload: {
  orderId?: string;
  paymentId?: string;
  amount?: number;
  reason?: string;
}): Promise<{ success: boolean; message: string; payment: PaymentRecord; order: RentalOrder }> {
  return apiRequest('/payments/refund/', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function refundRazorpayPayment(payload: {
  orderId?: string;
  paymentId?: string;
  amount?: number;
  reason?: string;
}): Promise<{ success: boolean; message: string; payment: PaymentRecord; order: RentalOrder }> {
  return apiRequest('/payments/refund/', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

// ---------- Services ----------

export async function getAdminServices(): Promise<AdminService[]> {
  return apiRequest<AdminService[]>('/services/');
}

export async function submitServiceRequest(req: Partial<ServiceRequest>): Promise<ServiceRequest> {
  return apiRequest<ServiceRequest>('/service-requests/', {
    method: 'POST',
    body: JSON.stringify(req),
  });
}
