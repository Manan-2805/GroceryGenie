import { ShieldCheck, Home as HomeIcon, Briefcase, PlusCircle } from 'lucide-react';
import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';

import { CustomDialog } from '../components/CustomDialog';
import { orderService, addressService, Address, CheckoutQuote } from '../services/api';

export const Checkout: React.FC = () => {
  const navigate = useNavigate();
  const [savedAddresses, setSavedAddresses] = useState<Address[]>([]);
  const [selectedAddressId, setSelectedAddressId] = useState<string | null>(null);
  const [useNewAddress, setUseNewAddress] = useState(false);
  const [loading, setLoading] = useState(true);

  // New Address Form State
  const [newAddress, setNewAddress] = useState({
    line1: '',
    line2: '',
    city: '',
    state: '',
    postal_code: '',
    country: 'India',
    label: 'Home',
  });

  const [placing, setPlacing] = useState(false);
  const [review, setReview] = useState<{ quote: CheckoutQuote; key: string } | null>(null);
  const formatMoney = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR' });

  // Custom Dialog States
  const [dialogOpen, setDialogOpen] = useState(false);
  const [dialogTitle, setDialogTitle] = useState('');
  const [dialogMessage, setDialogMessage] = useState('');
  const [onDialogClose, setOnDialogClose] = useState<(() => void) | undefined>(undefined);

  const showDialog = (title: string, message: string, onCloseCallback?: () => void) => {
    setDialogTitle(title);
    setDialogMessage(message);
    setOnDialogClose(() => onCloseCallback);
    setDialogOpen(true);
  };

  const fetchAddresses = async () => {
    try {
      const list = await addressService.list();
      setSavedAddresses(list);
      if (list.length > 0) {
        const defaultAddr = list.find((a) => a.is_default) || list[0];
        if (defaultAddr !== undefined) {
          setSelectedAddressId(defaultAddr.id);
        } else {
          setUseNewAddress(true);
        }
      } else {
        setUseNewAddress(true);
      }
    } catch (e) {
      console.error(e);
      setUseNewAddress(true);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void fetchAddresses();
  }, []);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    let finalAddressPayload: Record<string, string>;

    if (useNewAddress) {
      if (
        newAddress.line1.trim().length === 0 ||
        newAddress.city.trim().length === 0 ||
        newAddress.postal_code.trim().length === 0
      ) {
        showDialog('Error', 'Please fill out all required address fields.');
        return;
      }
      finalAddressPayload = {
        line1: newAddress.line1,
        line2: newAddress.line2.trim(),
        city: newAddress.city.trim(),
        state: newAddress.state.trim(),
        postal_code: newAddress.postal_code,
        country: newAddress.country,
        label: newAddress.label,
      };
    } else {
      const selected = savedAddresses.find((a) => a.id === selectedAddressId);
      if (!selected) {
        showDialog('Error', 'Please select a delivery address.');
        return;
      }
      finalAddressPayload = {
        line1: selected.line1,
        line2: typeof selected.line2 === 'string' ? selected.line2 : '',
        city: selected.city,
        state: typeof selected.state === 'string' ? selected.state : '',
        postal_code: selected.postal_code,
        country: selected.country,
        label: selected.label,
      };
    }

    setPlacing(true);
    try {
      const payload =
        useNewAddress || selectedAddressId === null
          ? { delivery_address: finalAddressPayload }
          : { address_id: selectedAddressId };
      setReview({ quote: await orderService.quote(payload), key: window.crypto.randomUUID() });
    } catch {
      showDialog('Checkout unavailable', 'Check your cart and delivery address, then try again.');
    } finally {
      setPlacing(false);
    }
  };

  const placeReviewedOrder = async () => {
    if (review === null || placing) return;
    setPlacing(true);
    try {
      const order = await orderService.place(review.quote.id, review.key);
      setReview(null);
      showDialog('Order placed', `Simulated payment complete. Order ID: ${order.id}`, () => {
        void navigate('/orders');
      });
    } catch {
      showDialog(
        'Could not complete checkout',
        'Retry this payment or return to your cart to review a new quote.'
      );
    } finally {
      setPlacing(false);
    }
  };

  const closeDialog = () => {
    setDialogOpen(false);
    if (typeof onDialogClose === 'function') {
      onDialogClose();
    }
  };

  const dialogProps = {
    isOpen: dialogOpen,
    title: dialogTitle,
    message: dialogMessage,
    onClose: closeDialog,
  };

  if (loading) {
    return <div className="p-8 text-center text-muted">Loading checkout...</div>;
  }

  return (
    <div className="max-w-xl mx-auto py-8 px-4 space-y-6 text-left">
      <div>
        <h1 className="text-3xl font-semibold text-heading">Checkout</h1>
        <p className="text-sm text-muted">
          Select or enter a delivery address to complete your order
        </p>
      </div>

      {review === null && (
        <form onSubmit={handleSubmit} className="surface-card p-6 space-y-6">
          <h3 className="font-bold text-lg text-heading flex items-center gap-2 border-b pb-3 dark:border-gray-900">
            <ShieldCheck className="text-accent" />
            <span>Delivery Details</span>
          </h3>

          {/* Saved Addresses Section */}
          {savedAddresses.length > 0 && (
            <div className="space-y-3">
              <p className="text-sm font-semibold text-muted" id="delivery-address-heading">
                Select a delivery address
              </p>
              <div
                className="grid grid-cols-1 gap-3"
                role="group"
                aria-labelledby="delivery-address-heading"
              >
                {savedAddresses.map((addr) => {
                  const isSelected = !useNewAddress && selectedAddressId === addr.id;
                  return (
                    <button
                      type="button"
                      aria-pressed={isSelected}
                      key={addr.id}
                      onClick={() => {
                        setUseNewAddress(false);
                        setSelectedAddressId(addr.id);
                      }}
                      className={`p-4 border rounded-xl cursor-pointer text-left transition flex items-start gap-3 bg-surface ${
                        isSelected
                          ? 'border-accent ring-1 ring-accent'
                          : 'border-border hover:bg-gray-50/50 dark:hover:bg-gray-900/20'
                      }`}
                    >
                      <div className="mt-0.5 text-accent">
                        {typeof addr.label === 'string' && addr.label.toLowerCase() === 'work' ? (
                          <Briefcase size={16} />
                        ) : (
                          <HomeIcon size={16} />
                        )}
                      </div>
                      <div className="flex-1 text-xs">
                        <p className="font-bold text-heading uppercase tracking-wide text-[9px] mb-1">
                          {addr.label} {addr.is_default === true ? '(Default)' : ''}
                        </p>
                        <p className="font-medium text-heading">
                          {addr.line1}{' '}
                          {typeof addr.line2 === 'string' && addr.line2.trim().length > 0
                            ? `, ${addr.line2}`
                            : ''}
                        </p>
                        <p className="text-muted mt-0.5">
                          {addr.city}, {addr.state} - {addr.postal_code}, {addr.country}
                        </p>
                      </div>
                    </button>
                  );
                })}
              </div>

              <button
                type="button"
                onClick={() => setUseNewAddress(true)}
                className={`flex items-center gap-1.5 text-xs font-bold transition mt-2 ${
                  useNewAddress ? 'text-accent' : 'text-muted hover:text-accent'
                }`}
              >
                <PlusCircle size={16} />
                <span>Deliver to a new address</span>
              </button>
            </div>
          )}

          {/* New Address Fields */}
          {useNewAddress && (
            <div className="space-y-4 pt-2 border-t dark:border-gray-900">
              {savedAddresses.length > 0 && (
                <div className="flex justify-between items-center">
                  <span className="text-xs font-bold text-accent">New Delivery Address</span>
                  <button
                    type="button"
                    onClick={() => {
                      setUseNewAddress(false);
                      if (savedAddresses.length > 0 && selectedAddressId === null) {
                        const firstAddr = savedAddresses[0];
                        if (firstAddr) {
                          setSelectedAddressId(firstAddr.id);
                        }
                      }
                    }}
                    className="text-xs font-bold text-muted hover:text-gray-600"
                  >
                    Cancel
                  </button>
                </div>
              )}

              {/* Address Label */}
              <div className="grid grid-cols-2 gap-4">
                <div className="space-y-1">
                  <label
                    htmlFor="checkout-field-1"
                    className="text-[10px] font-bold text-muted uppercase"
                  >
                    Address Label
                  </label>
                  <input
                    id="checkout-field-1"
                    type="text"
                    required
                    value={newAddress.label}
                    onChange={(e) => setNewAddress((a) => ({ ...a, label: e.target.value }))}
                    placeholder="Home, Office, Work"
                    className="w-full px-3 py-2 border dark:border-gray-800 bg-surface rounded-xl focus:outline-none focus:ring-1 focus:ring-accent text-xs"
                  />
                </div>
                <div className="space-y-1">
                  <label
                    htmlFor="checkout-field-2"
                    className="text-[10px] font-bold text-muted uppercase"
                  >
                    Country
                  </label>
                  <input
                    id="checkout-field-2"
                    type="text"
                    required
                    value={newAddress.country}
                    onChange={(e) => setNewAddress((a) => ({ ...a, country: e.target.value }))}
                    placeholder="Ireland"
                    className="w-full px-3 py-2 border dark:border-gray-800 bg-surface rounded-xl focus:outline-none focus:ring-1 focus:ring-accent text-xs"
                  />
                </div>
              </div>

              {/* Line 1 */}
              <div className="space-y-1">
                <label
                  htmlFor="checkout-field-3"
                  className="text-[10px] font-bold text-muted uppercase"
                >
                  Street Address
                </label>
                <input
                  id="checkout-field-3"
                  type="text"
                  required
                  value={newAddress.line1}
                  onChange={(e) => setNewAddress((a) => ({ ...a, line1: e.target.value }))}
                  placeholder="123 Main Street"
                  className="w-full px-3 py-2 border dark:border-gray-800 bg-surface rounded-xl focus:outline-none focus:ring-1 focus:ring-accent text-xs"
                />
              </div>

              {/* Line 2 */}
              <div className="space-y-1">
                <label
                  htmlFor="checkout-field-4"
                  className="text-[10px] font-bold text-muted uppercase"
                >
                  Apt, Suite, Unit (Optional)
                </label>
                <input
                  id="checkout-field-4"
                  type="text"
                  value={newAddress.line2}
                  onChange={(e) => setNewAddress((a) => ({ ...a, line2: e.target.value }))}
                  placeholder="Apt 4B"
                  className="w-full px-3 py-2 border dark:border-gray-800 bg-surface rounded-xl focus:outline-none focus:ring-1 focus:ring-accent text-xs"
                />
              </div>

              {/* City & State & Postal Code */}
              <div className="grid grid-cols-3 gap-3">
                <div className="space-y-1">
                  <label
                    htmlFor="checkout-field-5"
                    className="text-[10px] font-bold text-muted uppercase"
                  >
                    City
                  </label>
                  <input
                    id="checkout-field-5"
                    type="text"
                    required
                    value={newAddress.city}
                    onChange={(e) => setNewAddress((a) => ({ ...a, city: e.target.value }))}
                    placeholder="Pune"
                    className="w-full px-3 py-2 border dark:border-gray-800 bg-surface rounded-xl focus:outline-none focus:ring-1 focus:ring-accent text-xs"
                  />
                </div>

                <div className="space-y-1">
                  <label
                    htmlFor="checkout-field-6"
                    className="text-[10px] font-bold text-muted uppercase"
                  >
                    State
                  </label>
                  <input
                    id="checkout-field-6"
                    type="text"
                    required
                    value={newAddress.state}
                    onChange={(e) => setNewAddress((a) => ({ ...a, state: e.target.value }))}
                    placeholder="Maharashtra"
                    className="w-full px-3 py-2 border dark:border-gray-800 bg-surface rounded-xl focus:outline-none focus:ring-1 focus:ring-accent text-xs"
                  />
                </div>

                <div className="space-y-1">
                  <label
                    htmlFor="checkout-field-7"
                    className="text-[10px] font-bold text-muted uppercase"
                  >
                    Postal Code
                  </label>
                  <input
                    id="checkout-field-7"
                    type="text"
                    required
                    value={newAddress.postal_code}
                    onChange={(e) => setNewAddress((a) => ({ ...a, postal_code: e.target.value }))}
                    placeholder="411001"
                    className="w-full px-3 py-2 border dark:border-gray-800 bg-surface rounded-xl focus:outline-none focus:ring-1 focus:ring-accent text-xs"
                  />
                </div>
              </div>
            </div>
          )}

          <div className="pt-4">
            <button
              type="submit"
              disabled={placing}
              className="w-full py-3 bg-accent hover:bg-accent-hover text-on-accent rounded-xl font-bold transition flex justify-center items-center gap-2 shadow-lg"
            >
              {placing ? 'Preparing order…' : 'Review order'}
            </button>
          </div>
        </form>
      )}
      {review !== null && (
        <section className="surface-card p-6 space-y-4" aria-label="Review order">
          <h2 className="text-lg font-semibold">Review your order</h2>
          <ul>
            {review.quote.lines.map((line) => (
              <li key={line.product_id}>
                {line.quantity} × {line.name} ({line.package}) ·{' '}
                {formatMoney.format(Number(line.price))} each
              </li>
            ))}
          </ul>
          <p className="font-semibold">Total {formatMoney.format(Number(review.quote.total))}</p>
          <p className="text-muted">Payment is simulated. No money is charged.</p>
          <div className="flex gap-3">
            <button className="btn-secondary" disabled={placing} onClick={() => setReview(null)}>
              Back
            </button>
            <button
              className="btn-primary"
              disabled={placing}
              onClick={() => void placeReviewedOrder()}
            >
              {placing ? 'Placing order…' : 'Simulate payment and place order'}
            </button>
          </div>
        </section>
      )}

      <CustomDialog {...dialogProps} />
    </div>
  );
};
