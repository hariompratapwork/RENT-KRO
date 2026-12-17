import React from 'react';
import { AlertTriangle, RefreshCw } from 'lucide-react';
import { RentalItem, ItemCategory } from '../types';
import { RentalCard } from './RentalCard';

interface PopularRentalsProps {
  items: RentalItem[];
  selectedCategory: string;
  onSelectCategory: (cat: ItemCategory | 'All') => void;
  savedItemIds: string[];
  onToggleSave: (itemId: string, e: React.MouseEvent) => void;
  onSelectItem: (item: RentalItem) => void;
  isLoading?: boolean;
  backendError?: string | null;
  onRetry?: () => void;
}

export const PopularRentals: React.FC<PopularRentalsProps> = ({
  items,
  selectedCategory,
  onSelectCategory,
  savedItemIds,
  onToggleSave,
  onSelectItem,
  isLoading = false,
  backendError = null,
  onRetry,
}) => {
  return (
    <section id="rentals" className="py-12 sm:py-16 bg-[#050708] border-t border-[#24313C]/50">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        
        {/* SECTION HEADER */}
        <div className="flex items-center justify-between mb-8">
          <div className="flex items-center gap-3">
            <h2 className="text-2xl sm:text-3xl font-extrabold text-[#F5F7FA] tracking-tight">
              Popular near you
            </h2>
            <div className="w-8 h-[2px] bg-[#C8FF00] rounded-full"></div>
          </div>

          <span className="text-xs font-semibold text-[#94A3B8] px-3 py-1 rounded-full bg-[#0B1014] border border-[#24313C]">
            {items.length} available items
          </span>
        </div>

        {/* CONNECTION ERROR STATE */}
        {backendError && items.length === 0 ? (
          <div className="rounded-2xl bg-[#0B1014] border border-red-500/30 p-8 text-center space-y-4">
            <div className="w-12 h-12 mx-auto rounded-full bg-red-500/10 border border-red-500/30 flex items-center justify-center text-red-400">
              <AlertTriangle className="w-6 h-6" />
            </div>
            <div className="space-y-1 max-w-lg mx-auto">
              <h3 className="text-lg font-bold text-white">Marketplace Backend Unavailable</h3>
              <p className="text-sm text-[#94A3B8]">{backendError}</p>
            </div>
            {onRetry && (
              <button
                onClick={onRetry}
                className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-[#C8FF00] text-black text-xs font-extrabold hover:bg-[#d6ff33] cursor-pointer transition-all"
              >
                <RefreshCw className="w-3.5 h-3.5" />
                Retry Connection
              </button>
            )}
          </div>
        ) : isLoading && items.length === 0 ? (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-6">
            {[1, 2, 3].map((slot) => (
              <div key={slot} className="h-80 rounded-2xl bg-[#0B1014] border border-[#24313C] animate-pulse" />
            ))}
          </div>
        ) : items.length === 0 ? (
          <div className="rounded-2xl bg-[#0B1014] border border-[#24313C] p-8 text-center space-y-3">
            <p className="text-sm font-semibold text-[#F5F7FA]">No listings match "{selectedCategory}" right now.</p>
            {selectedCategory !== 'All' && (
              <button
                onClick={() => onSelectCategory('All')}
                className="px-4 py-2 rounded-xl bg-white/5 border border-white/10 text-xs font-bold text-[#C8FF00] hover:bg-white/10 cursor-pointer"
              >
                Show all categories
              </button>
            )}
          </div>
        ) : (
          /* PRODUCT GRID */
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-6">
            {items.map((item) => (
              <RentalCard
                key={item.id}
                item={item}
                onSelect={onSelectItem}
                isSaved={savedItemIds.includes(item.id)}
                onToggleSave={onToggleSave}
              />
            ))}
          </div>
        )}

      </div>
    </section>
  );
};
