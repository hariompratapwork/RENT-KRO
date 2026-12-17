export type ItemCategory =
  | 'Electronics'
  | 'Study'
  | 'Gaming'
  | 'Travel'
  | 'Sports'
  | 'Photography'
  | 'College Essentials';

export type ItemCondition = 'Like New' | 'Excellent' | 'Good' | 'Fair';

export interface Owner {
  id: string;
  name: string;
  avatar: string;
  campus: string;
  hostelOrDept: string;
  rating: number;
  rentalsCompleted: number;
  verifiedStudent: boolean;
  joinYear: string;
  upiId?: string;
  upiQrUrl?: string;
}

export interface Review {
  id: string;
  userName: string;
  userAvatar: string;
  rating: number;
  date: string;
  comment: string;
}

export interface RentalItem {
  id: string;
  title: string;
  category: ItemCategory;
  pricePerDay: number;
  securityDeposit: number;
  rating: number;
  reviewCount: number;
  location: string;
  campus: string;
  imageUrl: string;
  images?: string[];
  condition: ItemCondition;
  isPopular?: boolean;
  availableNow: boolean;
  ownerUpiId?: string;
  ownerUpiQrUrl?: string;
  owner: Owner;
  isOwner?: boolean;
  description: string;
  highlights: string[];
  includedItems: string[];
  reviews: Review[];
  featured?: boolean;
}

export interface Campus {
  id: string;
  name: string;
  shortName: string;
  city: string;
  studentCount: string;
}

export interface FilterState {
  searchQuery: string;
  category: ItemCategory | 'All';
  campus: string;
  duration: 'Daily' | 'Weekend' | 'Weekly' | 'All';
  maxPrice: number;
  condition: ItemCondition | 'All';
  sortBy: 'popular' | 'price-low' | 'price-high' | 'rating';
  availableOnly: boolean;
}

export type OrderStatus =
  | 'AWAITING_PAYMENT'
  | 'PAYMENT_PROOF_SUBMITTED'
  | 'PAYMENT_CONFIRMED_BY_OWNER'
  | 'PAYMENT_DISPUTED'
  | 'READY_FOR_PICKUP'
  | 'RENTAL_IN_PROGRESS'
  | 'RENTAL_OVERDUE'
  | 'RETURN_PENDING_CONFIRMATION'
  | 'DEPOSIT_REFUND_PENDING_CONFIRMATION'
  | 'DEPOSIT_REFUND_COMPLETED'
  | 'CANCELLED'
  | 'REQUESTED'
  | 'ACCEPTED'
  | 'PAID'
  | 'ACTIVE_RENTAL'
  | 'RETURNED'
  | 'COMPLETED'
  | 'DISPUTED';

export type PaymentStatus =
  | 'UNPAID'
  | 'CREATED'
  | 'PENDING'
  | 'AUTHORIZED'
  | 'CAPTURED'
  | 'FAILED'
  | 'REFUND_PENDING'
  | 'PARTIALLY_REFUNDED'
  | 'REFUNDED'
  | 'DISPUTED';

export type DepositStatus =
  | 'DEPOSIT_NOT_CONFIRMED'
  | 'DEPOSIT_HELD_BY_OWNER'
  | 'REFUND_PENDING_CONFIRMATION'
  | 'REFUND_COMPLETED'
  | 'DISPUTED';

export interface PaymentRecord {
  id: string;
  orderId: string;
  gateway: string;
  mode: 'test' | 'live';
  razorpayOrderId: string;
  razorpayPaymentId?: string | null;
  razorpayRefundId?: string | null;
  amountPaise: number;
  amountInr: number;
  rentalFeeInr: number;
  platformFeePaise?: number;
  platformFeeInr?: number;
  securityDepositInr: number;
  commissionInr: number;
  currency: string;
  status: PaymentStatus;
  signatureVerified: boolean;
  refundAmountInr: number;
  refundStatus: string;
  failureReason?: string;
  routeSettlementStatus?: string;
  capturedAt?: string | null;
  refundedAt?: string | null;
  createdAt: string;
}

export interface PaymentDetails {
  method: string;
  status?: PaymentStatus;
  transactionId: string;
  timestamp: string;
  rentalFee: number;
  platformFee: number;
  securityDeposit: number;
  totalPaid: number;
  ownerUpiId?: string;
  ownerUpiQrUrl?: string;
  renterPaidConfirmed?: boolean;
  renterPaidAt?: string | null;
  ownerPaymentConfirmed?: boolean;
  ownerPaymentConfirmedAt?: string | null;
  commissionRate?: number;
  commissionAmount?: number;
  commissionStatus?: 'UNPAID' | 'SETTLED';
  depositStatus?: DepositStatus;
}

export interface RentalRequestRecord {
  id: string;
  item: RentalItem;
  renterName: string;
  renterEmail: string;
  durationMode: 'HOURLY' | 'DAILY';
  durationValue: number;
  startDate: string;
  endDate: string;
  pickupLocation: string;
  notes: string;
  quotedRentalFee: number;
  quotedSecurityDeposit: number;
  status: 'PENDING' | 'ACCEPTED' | 'REJECTED' | 'CANCELLED';
  rejectionReason?: string;
  orderId?: string | null;
  created_at: string;
}

export interface RentalOrder {
  orderId: string;
  pickupCode: string;
  qrPayload: string;
  item: RentalItem;
  renterName: string;
  renterEmail: string;
  renterCampus: string;
  durationMode: 'HOURLY' | 'DAILY';
  durationValue: number;
  startDate: string;
  endDate: string;
  bookingStartDate?: string | null;
  bookingEndDate?: string | null;
  pickupTime: string;
  pickupLocation: string;
  status: OrderStatus;
  paymentStatus?: PaymentStatus;
  paymentMethod?: string;
  payment: PaymentDetails;
  latestPayment?: PaymentRecord | null;
  viewerRole?: 'RENTER' | 'OWNER' | 'ADMIN' | null;
  ownerUpiId?: string;
  ownerUpiQrUrl?: string;
  paymentProofUrl?: string | null;
  upiReferenceNo?: string | null;
  renterPaidConfirmed?: boolean;
  renterPaidAt?: string | null;
  ownerPaymentConfirmed?: boolean;
  ownerPaymentConfirmedAt?: string | null;
  ownerPaymentRejected?: boolean;
  ownerPaymentRejectedAt?: string | null;
  paymentDisputeReason?: string | null;
  commissionRate?: number;
  commissionAmount?: number;
  commissionStatus?: 'UNPAID' | 'SETTLED';
  commissionSettledAt?: string | null;
  depositStatus?: DepositStatus;
  renterHandoverConfirmed?: boolean;
  renterHandoverAt?: string | null;
  ownerHandoverConfirmed?: boolean;
  ownerHandoverAt?: string | null;
  pickupChecklist?: Record<string, boolean>;
  returnChecklist?: Record<string, boolean>;
  pickupPhotos?: string[];
  returnPhotos?: string[];
  renterReturnConfirmed?: boolean;
  renterReturnAt?: string | null;
  ownerReturnConfirmed?: boolean;
  ownerReturnAt?: string | null;
  actualReturnTime?: string | null;
  ownerDepositReturned?: boolean;
  ownerDepositReturnedAt?: string | null;
  renterDepositReceived?: boolean;
  renterDepositReceivedAt?: string | null;
  disputeReason?: string | null;
  disputedBy?: string | null;
  disputedAt?: string | null;
  disputeResolution?: string | null;
  videoRecorded?: boolean;
  videoTimestamp?: string;
  studentIdCardUrl?: string;
  idCardVerified?: boolean;
  rentalStartTime?: number;
  rentalEndTime?: number;
}

export type AdminServiceType =
  | 'Photography'
  | 'Content Writing'
  | 'Video Editor'
  | 'Graphic Designer';

export interface AdminService {
  id: string;
  title: AdminServiceType;
  subtitle: string;
  description: string;
  startingPrice: string;
  iconName: string;
  imageUrl: string;
  deliverables: string[];
}

export interface ServiceRequest {
  id: string;
  serviceType: AdminServiceType;
  studentName: string;
  studentEmail: string;
  campus: string;
  details: string;
  deadline: string;
  status: 'PENDING' | 'ACCEPTED' | 'IN_PROGRESS' | 'COMPLETED';
}

export interface AuthUser {
  id: string;
  email: string;
  name: string;
  avatar?: string;
  campus?: string;
  hostelOrDept?: string;
  verifiedStudent: boolean;
  isOtpVerified: boolean;
  isAdmin?: boolean;
}

export interface CategorySummary {
  name: string;
  count: number;
}

export interface NotificationRecord {
  id: string;
  title: string;
  message: string;
  notificationType: 'REQUEST' | 'ORDER' | 'MESSAGE' | 'PAYMENT' | 'SYSTEM';
  relatedOrderId?: string;
  isRead: boolean;
  createdAt: string;
}
