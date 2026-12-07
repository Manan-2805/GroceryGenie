import { Plus, Trash2, PenLine, Eye, EyeOff, Filter, X, Box } from 'lucide-react';
import React, { useCallback, useEffect, useState, useRef } from 'react';

import { CustomDialog } from '../components/CustomDialog';
import { DataTable, Column } from '../components/DataTable';
import {
  GroceryFactsFields,
  emptyFacts,
  formFacts,
  productFacts,
} from '../components/GroceryFactsFields';
import { ProductImage } from '../components/ProductImage';
import { productService, Product, api } from '../services/api';

export const InventoryManagement: React.FC = () => {
  if (import.meta.env.DEV) {
    // eslint-disable-next-line no-console
    console.log('[Dev Render] InventoryManagement Page');
  }

  const [products, setProducts] = useState<Product[]>([]);
  const [loading, setLoading] = useState(true);
  const [page, setPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);

  // Filter states
  const [filterCategory, setFilterCategory] = useState<string>('All');
  const [filterStatus, setFilterStatus] = useState<string>('All'); // All, Active, Inactive
  const [filterStock, setFilterStock] = useState<string>('All'); // All, Low (< 10), Out of Stock

  // New Product Form state
  const [newFacts, setNewFacts] = useState(emptyFacts);
  const [editFacts, setEditFacts] = useState(emptyFacts);
  const [stockAddition, setStockAddition] = useState('');
  const [savingStock, setSavingStock] = useState(false);
  const stockKey = useRef(window.crypto.randomUUID());
  const [showAddForm, setShowAddForm] = useState(false);
  const [newProduct, setNewProduct] = useState({
    name: '',
    description: '',
    category: 'Produce',
    price: '',
    stock: '',
  });

  // Edit Slide-over state
  const [editingProductId, setEditingProductId] = useState<string | null>(null);
  const editDrawer = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = editDrawer.current;
    if (editingProductId !== null && dialog && !dialog.open) dialog.showModal();
  }, [editingProductId]);
  const [editForm, setEditForm] = useState({
    name: '',
    description: '',
    category: 'Produce',
    price: '',
    stock: '',
    is_active: true,
  });

  // Reference for dirty checking
  const originalProductRef = useRef<Product | null>(null);
  const pageRef = useRef(page);

  useEffect(() => {
    pageRef.current = page;
  }, [page]);

  const categories = [
    'Dairy & Eggs',
    'Produce',
    'Pantry',
    'Bakery',
    'Beverages',
    'Frozen',
    'Snacks',
  ];

  // Custom Dialog States
  const [dialogOpen, setDialogOpen] = useState(false);
  const [dialogTitle, setDialogTitle] = useState('');
  const [dialogMessage, setDialogMessage] = useState('');
  const [dialogConfirm, setDialogConfirm] = useState(false);
  const [onConfirmCallback, setOnConfirmCallback] = useState<(() => void) | undefined>(undefined);

  // Image Upload States
  const [uploadingImage, setUploadingImage] = useState(false);
  const [uploadedImageUrl, setUploadedImageUrl] = useState<string>('');

  const showDialog = (
    title: string,
    message: string,
    isConfirm = false,
    onConfirm?: () => void
  ) => {
    setDialogTitle(title);
    setDialogMessage(message);
    setDialogConfirm(isConfirm);
    setOnConfirmCallback(() => onConfirm);
    setDialogOpen(true);
  };

  const handleImageFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;

    // Proper client side validations (type and size)
    if (!file.type.startsWith('image/')) {
      showDialog('Error', 'Invalid file type. Only images (JPG, PNG, GIF, WEBP) are allowed.');
      e.target.value = '';
      return;
    }
    if (file.size > 5 * 1024 * 1024) {
      showDialog('Error', 'File size exceeds maximum limit of 5MB.');
      e.target.value = '';
      return;
    }

    const formData = new FormData();
    formData.append('file', file);

    setUploadingImage(true);
    try {
      const res = await api.post<{ url?: unknown }>('/products/upload', formData, {
        headers: {
          'Content-Type': 'multipart/form-data',
        },
      });
      setUploadedImageUrl(typeof res.data.url === 'string' ? res.data.url : '');
    } catch (err) {
      console.error(err);
      showDialog('Error', 'Failed to upload image file.');
    } finally {
      setUploadingImage(false);
    }
  };

  const fetchProducts = useCallback(
    async (pageNum: number = pageRef.current) => {
      setLoading(true);
      try {
        const cat = filterCategory === 'All' ? undefined : filterCategory;
        const act = filterStatus === 'All' ? undefined : filterStatus === 'Active';
        const st = filterStock === 'All' ? undefined : filterStock === 'Low' ? 'low' : 'out';

        const data = await productService.listSeller(cat, act, st, pageNum, 10);
        setProducts(data.items);
        setTotalPages(data.pages);
      } catch (e) {
        console.error(e);
      } finally {
        setLoading(false);
      }
    },
    [filterCategory, filterStatus, filterStock]
  );

  // Fetch when page or filters change (since fetchProducts identity changes on filters)
  useEffect(() => {
    void fetchProducts(page);
  }, [fetchProducts, page]);

  // Reset page to 1 when filters change to fix second page pagination bug
  useEffect(() => {
    setPage(1);
  }, [filterCategory, filterStatus, filterStock]);

  const handleAddProductSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await productService.create({
        ...productFacts(newFacts),
        name: newProduct.name,
        description: newProduct.description,
        category: newProduct.category,
        price: parseFloat(newProduct.price),
        stock: parseInt(newProduct.stock),
        image_url: uploadedImageUrl || '',
      });

      showDialog('Success', 'Product successfully added to catalog.');
      setShowAddForm(false);
      setNewFacts(emptyFacts);
      setNewProduct({
        name: '',
        description: '',
        category: 'Produce',
        price: '',
        stock: '',
      });
      setUploadedImageUrl('');
      void fetchProducts();
    } catch (err) {
      console.error(err);
      showDialog('Error', 'Failed to add product.');
    }
  };

  const handleEditClick = (product: Product) => {
    originalProductRef.current = product;
    setEditingProductId(product.id);
    setEditForm({
      name: product.name,
      description: product.description ?? '',
      category: product.category,
      price: product.price.toString(),
      stock: product.stock.toString(),
      is_active: product.is_active,
    });
    setEditFacts(formFacts(product));
    setStockAddition('');
    stockKey.current = window.crypto.randomUUID();
    setUploadedImageUrl(product.image_url ?? '');
  };

  const handleSaveEdit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (editingProductId === null) return;

    try {
      await productService.update(editingProductId, {
        ...productFacts(editFacts),
        name: editForm.name,
        description: editForm.description,
        category: editForm.category,
        price: parseFloat(editForm.price),
        stock: parseInt(editForm.stock),
        ...(originalProductRef.current ? { expected_stock: originalProductRef.current.stock } : {}),
        image_url: uploadedImageUrl || '',
        is_active: editForm.is_active,
      });

      showDialog('Success', 'Product successfully updated.');
      setEditingProductId(null);
      void fetchProducts();
    } catch (err) {
      console.error(err);
      showDialog('Error', 'Failed to update product.');
    }
  };

  const isFormDirty = () => {
    if (originalProductRef.current === null) return false;
    const orig = originalProductRef.current;
    return (
      editForm.name !== orig.name ||
      editForm.description !== (orig.description ?? '') ||
      JSON.stringify(editFacts) !== JSON.stringify(formFacts(orig)) ||
      editForm.category !== orig.category ||
      parseFloat(editForm.price) !== orig.price ||
      parseInt(editForm.stock) !== orig.stock ||
      editForm.is_active !== orig.is_active ||
      uploadedImageUrl !== (orig.image_url ?? '')
    );
  };

  const handleDeleteProduct = (productId: string) => {
    showDialog(
      'Confirm Deactivation',
      'Are you sure you want to deactivate this product? It will be hidden from customer catalog search.',
      true,
      async () => {
        try {
          await productService.delete(productId);
          showDialog('Success', 'Product successfully deactivated.');
          void fetchProducts();
        } catch (err) {
          console.error(err);
          showDialog('Error', 'Failed to deactivate product.');
        }
      }
    );
  };

  const getStatusColor = (active: boolean) => {
    return active
      ? 'bg-green-50 text-green-700 border border-green-200 dark:bg-green-950/20 dark:text-green-400 dark:border-green-900/50'
      : 'bg-gray-100 text-muted border border-gray-200 dark:bg-gray-900/20 dark:text-muted dark:border-gray-800';
  };

  // Define columns for DataTable
  const columns: Column<Product>[] = [
    {
      key: 'image_url',
      header: 'Product',
      render: (val, item) => (
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 bg-app rounded-lg p-1 flex items-center justify-center flex-shrink-0">
            <ProductImage
              src={typeof val === 'string' ? val : null}
              className="h-12 w-12 rounded-lg"
            />
          </div>
          <div>
            <p className="font-bold text-xs text-heading">{item.name}</p>
            <p
              className="text-[10px] text-muted truncate max-w-[200px]"
              title={typeof item.description === 'string' ? item.description : ''}
            >
              {typeof item.description === 'string' && item.description.trim().length > 0
                ? item.description
                : 'No description'}
            </p>
          </div>
        </div>
      ),
    },
    {
      key: 'category',
      header: 'Category',
      sortable: true,
      filterable: true,
      filterType: 'select',
      filterOptions: categories,
      render: (val) => (
        <span className="font-medium text-gray-600 dark:text-muted">{String(val)}</span>
      ),
    },
    {
      key: 'price',
      header: 'Price',
      sortable: true,
      render: (val) => <span className="font-bold text-heading">₹{Number(val).toFixed(2)}</span>,
    },
    {
      key: 'stock',
      header: 'Stock',
      sortable: true,
      render: (val) => {
        const qty = Number(val);
        const lowStockClass =
          qty === 0
            ? 'bg-red-50 text-red-600 border border-red-200 dark:bg-red-950/20 dark:text-red-400'
            : qty < 10
              ? 'bg-amber-50 text-amber-600 border border-amber-200 dark:bg-amber-950/20 dark:text-amber-400'
              : 'text-heading';
        return (
          <span className={`px-2.5 py-0.5 rounded font-semibold text-xs ${lowStockClass}`}>
            {qty}
          </span>
        );
      },
    },
    {
      key: 'sold_count',
      header: 'Sold',
      sortable: true,
      render: (val) => <span className="font-medium text-muted">{String(val)}</span>,
    },
    {
      key: 'is_active',
      header: 'Status',
      sortable: true,
      filterable: true,
      filterType: 'select',
      filterOptions: ['Active', 'Inactive'],
      render: (_, item) => (
        <span
          className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[10px] font-bold ${getStatusColor(item.is_active)}`}
        >
          {item.is_active ? <Eye size={10} /> : <EyeOff size={10} />}
          <span>{item.is_active ? 'Active' : 'Inactive'}</span>
        </span>
      ),
    },
    {
      key: 'actions',
      header: 'Actions',
      render: (_, item) => (
        <div className="flex gap-1.5 justify-center">
          <button
            onClick={() => handleEditClick(item)}
            className="p-1 text-accent border border-accent-border hover:bg-accent-bg dark:border-accent-border dark:hover:bg-accent-bg rounded-lg transition"
          >
            <PenLine size={14} />
          </button>
          <button
            onClick={() => handleDeleteProduct(item.id)}
            className="p-1 text-red-500 border border-red-200 hover:bg-red-50 dark:border-red-900/40 dark:hover:bg-red-950/20 rounded-lg transition"
          >
            <Trash2 size={14} />
          </button>
        </div>
      ),
    },
  ];

  if (loading && products.length === 0) {
    return <div className="p-8 text-center text-muted">Loading catalog inventory...</div>;
  }

  return (
    <div className="w-full min-h-screen bg-gray-50/50 dark:bg-gray-950 text-left">
      <div className="max-w-6xl mx-auto py-8 px-4 space-y-6">
        <div className="flex justify-between items-center gap-4">
          <div>
            <h1 className="text-3xl font-semibold text-heading">Inventory</h1>
            <p className="text-sm text-muted">
              Manage catalog products, pricing, stock levels, and upload images
            </p>
          </div>
          <button
            onClick={() => setShowAddForm((prev) => !prev)}
            className="flex items-center gap-1.5 px-4 py-2 bg-accent hover:bg-accent-hover text-on-accent rounded-xl font-bold text-xs transition shadow-sm"
          >
            <Plus size={14} />
            <span>Add Product</span>
          </button>
        </div>

        {/* Add Product Form */}
        {showAddForm && (
          <form
            onSubmit={handleAddProductSubmit}
            className="p-6 border dark:border-gray-900 rounded-2xl bg-surface grid grid-cols-1 md:grid-cols-3 gap-4 shadow-md"
          >
            <div className="md:col-span-3 flex justify-between items-center border-b pb-2 dark:border-gray-800">
              <h4 className="text-xs font-bold uppercase text-accent flex items-center gap-2">
                <Box size={14} />
                <span>New Product Form</span>
              </h4>
              <button
                type="button"
                onClick={() => setShowAddForm(false)}
                className="text-muted hover:text-gray-600"
              >
                <X size={16} />
              </button>
            </div>

            <div className="space-y-1">
              <label
                htmlFor="inventorymanagement-field-1"
                className="text-[10px] font-bold text-muted uppercase"
              >
                Product Name
              </label>
              <input
                id="inventorymanagement-field-1"
                type="text"
                required
                value={newProduct.name}
                onChange={(e) => setNewProduct((p) => ({ ...p, name: e.target.value }))}
                placeholder="Fresh Organic Strawberries"
                className="w-full px-3 py-2 border dark:border-gray-800 bg-surface rounded-xl text-xs focus:outline-none focus:ring-1 focus:ring-accent"
              />
            </div>

            <div className="space-y-1">
              <label
                htmlFor="inventorymanagement-field-2"
                className="text-[10px] font-bold text-muted uppercase"
              >
                Price (₹)
              </label>
              <input
                id="inventorymanagement-field-2"
                type="number"
                step="0.01"
                required
                value={newProduct.price}
                onChange={(e) => setNewProduct((p) => ({ ...p, price: e.target.value }))}
                placeholder="3.99"
                className="w-full px-3 py-2 border dark:border-gray-800 bg-surface rounded-xl text-xs focus:outline-none focus:ring-1 focus:ring-accent"
              />
            </div>

            <div className="space-y-1">
              <label
                htmlFor="inventorymanagement-field-3"
                className="text-[10px] font-bold text-muted uppercase"
              >
                Stock Qty
              </label>
              <input
                id="inventorymanagement-field-3"
                type="number"
                required
                value={newProduct.stock}
                onChange={(e) => setNewProduct((p) => ({ ...p, stock: e.target.value }))}
                placeholder="24"
                className="w-full px-3 py-2 border dark:border-gray-800 bg-surface rounded-xl text-xs focus:outline-none focus:ring-1 focus:ring-accent"
              />
            </div>

            <div className="space-y-1">
              <label
                htmlFor="inventorymanagement-field-4"
                className="text-[10px] font-bold text-muted uppercase"
              >
                Category
              </label>
              <select
                id="inventorymanagement-field-4"
                value={newProduct.category}
                onChange={(e) => setNewProduct((p) => ({ ...p, category: e.target.value }))}
                className="w-full px-3 py-2 border dark:border-gray-800 bg-surface rounded-xl text-xs focus:outline-none focus:ring-1 focus:ring-accent"
              >
                {categories.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            </div>

            <div className="md:col-span-2">
              <GroceryFactsFields values={newFacts} onChange={setNewFacts} />
            </div>
            <div className="md:col-span-2 space-y-1">
              <label
                htmlFor="inventorymanagement-field-5"
                className="text-[10px] font-bold text-muted uppercase"
              >
                Description
              </label>
              <textarea
                id="inventorymanagement-field-5"
                value={newProduct.description}
                onChange={(e) => setNewProduct((p) => ({ ...p, description: e.target.value }))}
                placeholder="Organic, sweet strawberries..."
                className="w-full h-20 px-3 py-2 border dark:border-gray-800 bg-white dark:bg-gray-955 rounded-xl text-xs focus:outline-none focus:ring-1 focus:ring-accent resize-none"
              />
            </div>

            <div className="md:col-span-3 space-y-1">
              <label
                htmlFor="inventorymanagement-field-6"
                className="text-[10px] font-bold text-muted uppercase font-medium"
              >
                Product Image File (Max 5MB)
              </label>
              <input
                id="inventorymanagement-field-6"
                type="file"
                accept="image/*"
                onChange={handleImageFileChange}
                className="w-full text-xs text-muted file:mr-3 file:py-1 file:px-3 file:rounded-lg file:border-0 file:text-xs file:font-bold file:bg-accent-bg file:text-accent dark:file:bg-accent-bg dark:file:text-accent hover:file:bg-accent-bg cursor-pointer"
              />
              {uploadingImage && <p className="text-[10px] text-muted">Uploading...</p>}
              {uploadedImageUrl && (
                <p className="text-[10px] text-green-600 truncate font-semibold">
                  Uploaded: {uploadedImageUrl}
                </p>
              )}
            </div>

            <div className="md:col-span-3 flex justify-end">
              <button
                type="submit"
                disabled={uploadingImage}
                className="px-6 py-2.5 bg-accent hover:bg-accent-hover disabled:opacity-50 text-on-accent rounded-xl text-xs font-bold transition shadow-sm"
              >
                Add to Catalog
              </button>
            </div>
          </form>
        )}

        {/* Filters Panel */}
        <div className="flex flex-wrap items-center gap-4 bg-surface p-4 rounded-xl border dark:border-gray-800 text-xs shadow-sm">
          <div className="flex items-center gap-1.5 text-muted font-bold uppercase tracking-wider text-[10px]">
            <Filter size={12} className="text-accent" />
            <span>Filters:</span>
          </div>

          <div className="flex items-center gap-1.5">
            <span className="text-muted font-medium">Category:</span>
            <select
              value={filterCategory}
              onChange={(e) => setFilterCategory(e.target.value)}
              className="bg-surface border dark:border-gray-800 rounded px-2 py-1 focus:outline-none"
            >
              <option value="All">All Categories</option>
              {categories.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </div>

          <div className="flex items-center gap-1.5">
            <span className="text-muted font-medium">Status:</span>
            <select
              value={filterStatus}
              onChange={(e) => setFilterStatus(e.target.value)}
              className="bg-surface border dark:border-gray-800 rounded px-2 py-1 focus:outline-none"
            >
              <option value="All">All Statuses</option>
              <option value="Active">Active Only</option>
              <option value="Inactive">Inactive Only</option>
            </select>
          </div>

          <div className="flex items-center gap-1.5">
            <span className="text-muted font-medium">Stock:</span>
            <select
              value={filterStock}
              onChange={(e) => setFilterStock(e.target.value)}
              className="bg-surface border dark:border-gray-800 rounded px-2 py-1 focus:outline-none"
            >
              <option value="All">All Stock Levels</option>
              <option value="Low">Low Stock (&lt; 10)</option>
              <option value="Out">Out of Stock</option>
            </select>
          </div>
        </div>

        {/* DataTable display */}
        <DataTable
          columns={columns}
          data={products}
          noDataMessage="No products match the current filters"
          exportFileName="catalog_inventory"
        />

        {totalPages > 1 && (
          <div className="flex justify-center items-center gap-4">
            <button
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              disabled={page === 1}
              className="px-4 py-2 text-xs font-bold rounded-lg border border-border hover:bg-gray-50 dark:hover:bg-gray-900 disabled:opacity-40 transition"
            >
              Previous
            </button>
            <span className="text-xs text-muted font-semibold">
              Page {page} of {totalPages}
            </span>
            <button
              onClick={() => setPage((prev) => Math.min(totalPages, prev + 1))}
              disabled={page === totalPages}
              className="px-4 py-2 text-xs font-bold rounded-lg border border-border hover:bg-gray-50 dark:hover:bg-gray-900 disabled:opacity-40 transition"
            >
              Next
            </button>
          </div>
        )}
      </div>

      {/* Edit Product Slide-over panel */}
      {editingProductId !== null && (
        <dialog
          ref={editDrawer}
          className="inventory-drawer"
          aria-labelledby="edit-product-title"
          onCancel={(event) => {
            event.preventDefault();
            setEditingProductId(null);
          }}
        >
          <form onSubmit={handleSaveEdit} className="flex h-full flex-col bg-surface text-left">
            <div className="flex-1 overflow-y-auto py-6 px-4 sm:px-6">
              <div className="flex items-start justify-between">
                <h2 id="edit-product-title" className="text-lg font-semibold text-heading">
                  Edit catalog product
                </h2>
                <button
                  type="button"
                  className="btn-ghost"
                  aria-label="Close product editor"
                  onClick={() => setEditingProductId(null)}
                >
                  <X size={20} />
                </button>
              </div>

              <div className="mt-8 space-y-6">
                <div className="space-y-1">
                  <label
                    htmlFor="inventorymanagement-field-7"
                    className="text-[10px] font-bold text-muted uppercase"
                  >
                    Product Name
                  </label>
                  <input
                    id="inventorymanagement-field-7"
                    type="text"
                    required
                    value={editForm.name}
                    onChange={(e) => setEditForm({ ...editForm, name: e.target.value })}
                    className="w-full px-3 py-2 border dark:border-gray-800 bg-transparent rounded-xl text-xs focus:outline-none focus:ring-1 focus:ring-accent"
                  />
                </div>

                <div className="space-y-1">
                  <label
                    htmlFor="inventorymanagement-field-8"
                    className="text-[10px] font-bold text-muted uppercase"
                  >
                    Description
                  </label>
                  <textarea
                    id="inventorymanagement-field-8"
                    rows={3}
                    value={editForm.description}
                    onChange={(e) => setEditForm({ ...editForm, description: e.target.value })}
                    className="w-full px-3 py-2 border dark:border-gray-800 bg-transparent rounded-xl text-xs focus:outline-none focus:ring-1 focus:ring-accent resize-none"
                  />
                </div>

                <GroceryFactsFields values={editFacts} onChange={setEditFacts} />
                <div className="flex items-end gap-2">
                  <label className="grid gap-1 text-xs">
                    Quantity to add
                    <input
                      className="rounded-lg border bg-transparent p-2"
                      type="number"
                      min={1}
                      max={100000}
                      value={stockAddition}
                      onChange={(event) => {
                        setStockAddition(event.target.value);
                        stockKey.current = window.crypto.randomUUID();
                      }}
                    />
                  </label>
                  <button
                    type="button"
                    className="rounded-lg bg-accent px-3 py-2 text-sm text-on-accent"
                    disabled={
                      savingStock ||
                      !Number.isInteger(Number(stockAddition)) ||
                      Number(stockAddition) < 1
                    }
                    onClick={() => {
                      if (editingProductId === null) return;
                      setSavingStock(true);
                      void productService
                        .addStock(editingProductId, Number(stockAddition), stockKey.current)
                        .then((updated) => {
                          if (originalProductRef.current)
                            originalProductRef.current = {
                              ...originalProductRef.current,
                              stock: updated.stock,
                            };
                          setEditForm((value) => ({
                            ...value,
                            stock: String(updated.stock),
                          }));
                          setStockAddition('');
                          stockKey.current = window.crypto.randomUUID();
                          void fetchProducts();
                        })
                        .catch(() =>
                          showDialog(
                            'Error',
                            'Stock could not be added. You can retry the same update.'
                          )
                        )
                        .finally(() => setSavingStock(false));
                    }}
                  >
                    Add stock
                  </button>
                </div>
                <div className="grid grid-cols-2 gap-4">
                  <div className="space-y-1">
                    <label
                      htmlFor="inventorymanagement-field-9"
                      className="text-[10px] font-bold text-muted uppercase"
                    >
                      Price (₹)
                    </label>
                    <input
                      id="inventorymanagement-field-9"
                      type="number"
                      step="0.01"
                      required
                      value={editForm.price}
                      onChange={(e) => setEditForm({ ...editForm, price: e.target.value })}
                      className="w-full px-3 py-2 border dark:border-gray-800 bg-transparent rounded-xl text-xs focus:outline-none focus:ring-1 focus:ring-accent"
                    />
                  </div>
                  <div className="space-y-1">
                    <label
                      htmlFor="inventorymanagement-field-10"
                      className="text-[10px] font-bold text-muted uppercase"
                    >
                      Stock Quantity
                    </label>
                    <input
                      id="inventorymanagement-field-10"
                      type="number"
                      required
                      value={editForm.stock}
                      onChange={(e) => setEditForm({ ...editForm, stock: e.target.value })}
                      className="w-full px-3 py-2 border dark:border-gray-800 bg-transparent rounded-xl text-xs focus:outline-none focus:ring-1 focus:ring-accent"
                    />
                  </div>
                </div>

                <div className="space-y-1">
                  <label
                    htmlFor="inventorymanagement-field-11"
                    className="text-[10px] font-bold text-muted uppercase"
                  >
                    Category
                  </label>
                  <select
                    id="inventorymanagement-field-11"
                    value={editForm.category}
                    onChange={(e) => setEditForm({ ...editForm, category: e.target.value })}
                    className="w-full px-3 py-2 border dark:border-gray-800 bg-transparent rounded-xl text-xs focus:outline-none focus:ring-1 focus:ring-accent"
                  >
                    {categories.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="space-y-1">
                  <label
                    htmlFor="inventorymanagement-field-12"
                    className="text-[10px] font-bold text-muted uppercase"
                  >
                    Product Image File (Max 5MB)
                  </label>
                  <input
                    id="inventorymanagement-field-12"
                    type="file"
                    accept="image/*"
                    onChange={handleImageFileChange}
                    className="w-full text-xs text-muted file:mr-3 file:py-1 file:px-3 file:rounded-lg file:border-0 file:text-xs file:font-bold file:bg-accent-bg file:text-accent dark:file:bg-accent-bg dark:file:text-accent hover:file:bg-accent-bg cursor-pointer"
                  />
                  {uploadingImage && <p className="text-[10px] text-muted">Uploading...</p>}
                  {uploadedImageUrl && (
                    <p className="text-[10px] text-green-600 truncate font-semibold">
                      Uploaded: {uploadedImageUrl}
                    </p>
                  )}
                </div>

                <div className="flex items-center justify-between border-t dark:border-gray-900 pt-4">
                  <div>
                    <label className="text-xs font-bold text-heading">Active Status</label>
                    <p className="text-[10px] text-muted">Visible to customer catalog</p>
                  </div>
                  <input
                    type="checkbox"
                    checked={editForm.is_active}
                    onChange={(e) => setEditForm({ ...editForm, is_active: e.target.checked })}
                    className="w-4 h-4 rounded text-accent focus:ring-accent dark:bg-gray-900 border-gray-300"
                  />
                </div>
              </div>
            </div>

            <div className="border-t dark:border-gray-900 p-4 flex gap-3 justify-end bg-app">
              <button
                type="button"
                onClick={() => setEditingProductId(null)}
                className="px-4 py-2 border dark:border-gray-800 rounded-xl text-xs font-bold hover:bg-gray-100 dark:hover:bg-gray-900"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={uploadingImage || !isFormDirty()}
                className="px-6 py-2 bg-accent hover:bg-accent-hover disabled:opacity-50 text-on-accent rounded-xl text-xs font-bold shadow-sm transition"
              >
                Save Changes
              </button>
            </div>
          </form>
        </dialog>
      )}

      <CustomDialog
        {...{
          isOpen: dialogOpen,
          title: dialogTitle,
          message: dialogMessage,
          isConfirm: dialogConfirm,
          onConfirm: onConfirmCallback ?? (() => setDialogConfirm(false)),
          onClose: () => {
            setDialogOpen(false);
            setDialogConfirm(false);
          },
        }}
      />
    </div>
  );
};
