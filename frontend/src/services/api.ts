import axios from 'axios';

// Detect base API URL
const BASE_URL = '/api/v1';
export const SESSION_EXPIRED = 'grocery-session-expired';

export function notifySessionExpired() {
  window.dispatchEvent(new Event(SESSION_EXPIRED));
}

type UnknownRecord = Record<string, unknown>;

type ApiResponse<T> = {
  data: T;
};

const isApiResponse = <T>(payload: ApiResponse<T> | T): payload is ApiResponse<T> => {
  return typeof payload === 'object' && payload !== null && 'data' in payload;
};

const extractApiData = <T>(payload: ApiResponse<T> | T): T => {
  if (typeof payload === 'string' || payload === null || payload === undefined) {
    return null as unknown as T;
  }
  return isApiResponse(payload) ? payload.data : payload;
};

export const api = axios.create({
  baseURL: BASE_URL,
  withCredentials: true,
  timeout: 12_000,
  headers: {
    'Content-Type': 'application/json',
  },
});

api.interceptors.response.use(
  (response) => {
    const convertNumericFields = (value: unknown): unknown => {
      if (value === null || value === undefined) return value;
      if (Array.isArray(value)) {
        return value.map((item) => convertNumericFields(item));
      }
      if (typeof value === 'object') {
        const record = value as UnknownRecord;
        const converted: UnknownRecord = {};
        for (const [key, item] of Object.entries(record)) {
          if (
            ['price', 'total', 'avg_rating', 'price_at_purchase'].includes(key) &&
            item !== null &&
            item !== undefined
          ) {
            const numericValue = typeof item === 'number' ? item : Number(item);
            converted[key] = Number.isFinite(numericValue) ? numericValue : item;
          } else {
            converted[key] = convertNumericFields(item);
          }
        }
        return converted;
      }
      return value;
    };

    response.data = convertNumericFields(response.data);
    return response;
  },
  (error: unknown) => {
    if (
      axios.isAxiosError(error) &&
      error.response?.status === 401 &&
      error.config?.url !== '/auth/me'
    ) {
      notifySessionExpired();
    }
    return Promise.reject(error);
  }
);

export type UserProfile = {
  id: string;
  email: string;
  name: string;
  role: 'customer' | 'seller';
};

export type Product = {
  id: string;
  seller_id: string;
  name: string;
  description: string;
  category: string;
  price: number;
  stock: number;
  image_url?: string;
  avg_rating: number;
  sold_count: number;
  is_active: boolean;
  brand?: string;
  package?: string;
  cost_price?: string;
  ingredients?: string | null;
  dietary_tags?: string[] | null;
  allergens?: string[] | null;
  nutrition?: Record<string, string> | null;
  label_source?: string | null;
};

export type CartItem = {
  id: string;
  product_id: string;
  quantity: number;
  product: {
    id: string;
    name: string;
    price: number;
    image_url?: string;
    stock: number;
  };
};

export type Rating = {
  stars: number;
  comment: string;
};

export type OrderItem = {
  id: string;
  rating: Rating | null;
  product_id?: string;
  quantity: number;
  price_at_purchase: number;
  fulfillment_status?: Order['status'];
  product?: {
    id: string;
    name: string;
    price: number;
    image_url?: string;
    category?: string;
  };
};

export type Order = {
  id: string;
  customer_id: string;
  status: 'placed' | 'packed' | 'out_for_delivery' | 'delivered';
  total: number;
  delivery_address: Record<string, unknown>;
  created_at: string;
  packed_at: string | null;
  out_for_delivery_at: string | null;
  delivered_at: string | null;
  items: OrderItem[];
  fulfillments?: {
    id: string;
    seller_id: string;
    status: Order['status'];
    total: number;
    items: OrderItem[];
  }[];
};

export type PersistentFact = {
  id: string;
  fact_text: string;
  category: 'dietary' | 'preference' | 'instruction' | 'other';
  created_at: string;
};

export type Address = {
  id: string;
  user_id: string;
  label: string;
  line1: string;
  line2?: string;
  city: string;
  state: string;
  postal_code: string;
  country: string;
  is_default: boolean;
};

export const authService = {
  getMe: async (): Promise<UserProfile> => {
    const res = await api.get<ApiResponse<UserProfile> | UserProfile>('/auth/me');
    return extractApiData(res.data);
  },
  logout: async (): Promise<void> => {
    await api.post('/auth/logout');
  },
  switchRole: async (role: 'customer' | 'seller'): Promise<{ role: string }> => {
    const res = await api.patch<ApiResponse<{ role: string }> | { role: string }>(
      '/users/me/role',
      { role }
    );
    return extractApiData(res.data);
  },
};

export const productService = {
  list: async (
    category?: string,
    featured?: boolean,
    page = 1,
    limit = 20,
    minPrice?: number,
    maxPrice?: number,
    minRating?: number,
    onlyInStock?: boolean,
    search?: string,
    sortBy?: string,
    sortDir?: string,
    signal?: AbortSignal
  ): Promise<{
    items: Product[];
    total: number;
    page: number;
    limit: number;
    pages: number;
  }> => {
    const res = await api.get<
      ApiResponse<{
        items: Product[];
        total: number;
        page: number;
        limit: number;
        pages: number;
      }>
    >('/products', {
      ...(signal ? { signal } : {}),
      params: {
        category,
        featured,
        page,
        limit,
        min_price: minPrice,
        max_price: maxPrice,
        min_rating: minRating,
        only_in_stock: onlyInStock,
        search,
        sort_by: sortBy,
        sort_dir: sortDir,
      },
    });
    return extractApiData(res.data);
  },
  listSeller: async (
    category?: string,
    isActive?: boolean,
    stockLevel?: string,
    page = 1,
    limit = 20
  ): Promise<{
    items: Product[];
    total: number;
    page: number;
    limit: number;
    pages: number;
  }> => {
    const res = await api.get<
      ApiResponse<{
        items: Product[];
        total: number;
        page: number;
        limit: number;
        pages: number;
      }>
    >('/products/seller', {
      params: {
        category,
        is_active: isActive,
        stock_level: stockLevel,
        page,
        limit,
      },
    });
    return extractApiData(res.data);
  },
  get: async (id: string): Promise<Product> => {
    const res = await api.get<ApiResponse<Product>>(`/products/${id}`);
    return extractApiData(res.data);
  },
  create: async (
    data: Omit<Product, 'id' | 'seller_id' | 'avg_rating' | 'sold_count' | 'is_active'>
  ): Promise<Product> => {
    const res = await api.post<ApiResponse<Product>>('/products', data);
    return extractApiData(res.data);
  },
  addStock: async (id: string, quantity: number, key: string): Promise<Product> => {
    const res = await api.post<Product>(
      `/products/${id}/stock`,
      { quantity },
      { headers: { 'Idempotency-Key': key } }
    );
    return res.data;
  },
  update: async (
    id: string,
    data: Partial<Product> & { expected_stock?: number }
  ): Promise<Product> => {
    const res = await api.put<ApiResponse<Product>>(`/products/${id}`, data);
    return extractApiData(res.data);
  },
  delete: async (id: string): Promise<void> => {
    await api.delete(`/products/${id}`);
  },
};

export const cartService = {
  get: async (): Promise<CartItem[]> => {
    const res = await api.get<ApiResponse<CartItem[]>>('/cart');
    return extractApiData(res.data);
  },
  add: async (
    productId: string,
    quantity = 1,
    key = window.crypto.randomUUID()
  ): Promise<CartItem> => {
    const res = await api.post<ApiResponse<CartItem>>(
      '/cart',
      { product_id: productId, quantity },
      { headers: { 'Idempotency-Key': key } }
    );
    return extractApiData(res.data);
  },
  update: async (productId: string, quantity: number): Promise<CartItem> => {
    const res = await api.put<ApiResponse<CartItem>>(`/cart/${productId}`, { quantity });
    return extractApiData(res.data);
  },
  remove: async (productId: string): Promise<void> => {
    await api.delete(`/cart/${productId}`);
  },
};

export type CheckoutQuote = {
  id: string;
  total: number | string;
  expires_at: string;
  lines: {
    product_id: string;
    name: string;
    package: string;
    quantity: number;
    price: number | string;
  }[];
};
export const orderService = {
  reorder: async (id: string, key: string): Promise<{ added: number; unavailable: number }> => {
    const result = await api.post<{ added: number; unavailable: number }>(
      `/orders/${id}/reorder`,
      null,
      {
        headers: { 'Idempotency-Key': key },
      }
    );
    return result.data;
  },
  quote: async (
    payload: { address_id: string } | { delivery_address: Record<string, string> }
  ): Promise<CheckoutQuote> => {
    const res = await api.post<ApiResponse<CheckoutQuote> | CheckoutQuote>(
      '/orders/quotes',
      payload
    );
    return extractApiData(res.data);
  },
  place: async (quoteId: string, key: string): Promise<Order> => {
    const res = await api.post<ApiResponse<Order>>(
      '/orders',
      { quote_id: quoteId },
      { headers: { 'Idempotency-Key': key } }
    );
    return extractApiData(res.data);
  },
  list: async (
    page = 1,
    limit = 10
  ): Promise<{
    items: Order[];
    total: number;
    page: number;
    limit: number;
    pages: number;
  }> => {
    const res = await api.get<
      ApiResponse<{
        items: Order[];
        total: number;
        page: number;
        limit: number;
        pages: number;
      }>
    >('/orders', { params: { page, limit } });
    return extractApiData(res.data);
  },
  get: async (id: string): Promise<Order> => {
    const res = await api.get<ApiResponse<Order>>(`/orders/${id}`);
    return extractApiData(res.data);
  },
  listSellerQueue: async (
    page = 1,
    limit = 10,
    state?: 'pending'
  ): Promise<{
    items: Order[];
    total: number;
    page: number;
    limit: number;
    pages: number;
  }> => {
    const res = await api.get<
      ApiResponse<{
        items: Order[];
        total: number;
        page: number;
        limit: number;
        pages: number;
      }>
    >('/orders/seller/queue', { params: { page, limit, pending_only: state === 'pending' } });
    return extractApiData(res.data);
  },
  updateStatus: async (id: string, status: string): Promise<Order> => {
    const res = await api.put<ApiResponse<Order>>(`/orders/${id}/status`, { status });
    return extractApiData(res.data);
  },
};

export const memoryService = {
  listFacts: async (): Promise<PersistentFact[]> => {
    const res = await api.get<ApiResponse<PersistentFact[]>>('/users/facts');
    return extractApiData(res.data);
  },
  deleteFact: async (factId: string): Promise<void> => {
    await api.delete(`/users/facts/${factId}`);
  },
};

export const addressService = {
  list: async (): Promise<Address[]> => {
    const res = await api.get<ApiResponse<Address[]>>('/addresses');
    return extractApiData(res.data);
  },
  create: async (
    data: Omit<Address, 'id' | 'user_id' | 'is_default'> & { is_default?: boolean }
  ): Promise<Address> => {
    const res = await api.post<ApiResponse<Address>>('/addresses', data);
    return extractApiData(res.data);
  },
  update: async (id: string, data: Partial<Address>): Promise<Address> => {
    const res = await api.put<ApiResponse<Address>>(`/addresses/${id}`, data);
    return extractApiData(res.data);
  },
  delete: async (id: string): Promise<void> => {
    await api.delete(`/addresses/${id}`);
  },
};
