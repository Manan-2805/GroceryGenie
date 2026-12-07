import { ChevronUp, ChevronDown, Download } from 'lucide-react';
import React, { useMemo, useState } from 'react';

export type Column<T> = {
  key: string;
  header: string;
  sortable?: boolean;
  filterable?: boolean;
  filterType?: 'text' | 'select';
  filterOptions?: string[];
  render?: (value: unknown, item: T) => React.ReactNode;
  maxWidth?: string;
};

type DataTableProps<T> = {
  columns: Column<T>[];
  data: T[];
  noDataMessage?: string;
  maxHeight?: string;
  exportFileName?: string;
};

function createRowKey<T extends Record<string, unknown>>(item: T, rowIndex: number): string {
  const maybeId = item.id;
  if (typeof maybeId === 'string' && maybeId.trim().length > 0) {
    return maybeId;
  }
  return `${rowIndex}-${JSON.stringify(item)}`;
}

export function DataTable<T extends Record<string, unknown>>({
  columns,
  data,
  noDataMessage = 'No data available',
  maxHeight = 'max-h-[500px]',
  exportFileName = 'export',
}: DataTableProps<T>) {
  const [sortKey, setSortKey] = useState<string | null>(null);
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('asc');
  const [filters, setFilters] = useState<Record<string, string>>({});

  const autoFilterOptions = useMemo(() => {
    const optionsMap: Record<string, string[]> = {};
    columns.forEach((col) => {
      if (
        col.filterable === true &&
        col.filterType === 'select' &&
        col.filterOptions === undefined
      ) {
        const values = data
          .map((item) => {
            const value = item[col.key];
            return typeof value === 'string' && value.trim().length > 0 ? value : '';
          })
          .filter((value): value is string => value.length > 0);
        optionsMap[col.key] = Array.from(new Set(values));
      }
    });
    return optionsMap;
  }, [columns, data]);

  const handleSort = (key: string) => {
    if (sortKey === key) {
      if (sortDir === 'asc') {
        setSortDir('desc');
      } else {
        setSortKey(null);
      }
    } else {
      setSortKey(key);
      setSortDir('asc');
    }
  };

  const handleFilterChange = (key: string, value: string) => {
    setFilters((prev) => {
      const next = { ...prev };
      if (value.trim().length === 0) {
        delete next[key];
      } else {
        next[key] = value;
      }
      return next;
    });
  };

  const handleSortClick: React.MouseEventHandler<HTMLButtonElement> = (event) => {
    const key = event.currentTarget.dataset.sortKey;
    if (typeof key === 'string') {
      handleSort(key);
    }
  };

  const processedData = useMemo(() => {
    let result = [...data];

    Object.entries(filters).forEach(([key, filterValue]) => {
      const col = columns.find((candidate) => candidate.key === key);
      const isSelect = col?.filterType === 'select';

      result = result.filter((item) => {
        const value = item[key];
        const val = String(value ?? '').toLowerCase();
        const fVal = filterValue.toLowerCase();
        if (isSelect) {
          return val === fVal;
        }
        return val.includes(fVal);
      });
    });

    if (sortKey !== null) {
      result.sort((a, b) => {
        const rawA = a[sortKey];
        const rawB = b[sortKey];
        const numA = typeof rawA === 'number' ? rawA : Number(rawA);
        const numB = typeof rawB === 'number' ? rawB : Number(rawB);

        let valA: string | number;
        let valB: string | number;
        if (Number.isFinite(numA) && Number.isFinite(numB)) {
          valA = numA;
          valB = numB;
        } else {
          valA = String(rawA ?? '').toLowerCase();
          valB = String(rawB ?? '').toLowerCase();
        }

        if (valA < valB) return sortDir === 'asc' ? -1 : 1;
        if (valA > valB) return sortDir === 'asc' ? 1 : -1;
        return 0;
      });
    }

    return result;
  }, [columns, data, filters, sortDir, sortKey]);

  const handleExportCSV = () => {
    if (processedData.length === 0) return;

    const headers = columns.map((col) => `"${col.header.replace(/"/g, '""')}"`).join(',');

    const rows = processedData.map((item) => {
      return columns
        .map((col) => {
          let val = item[col.key];
          if (typeof val === 'object' && val !== null) {
            val = JSON.stringify(val);
          }
          const raw = String(val ?? '');
          const text =
            typeof val === 'string' && /^[\s]*[=+@-]|^[\t\r\n]/.test(raw) ? `'${raw}` : raw;
          const cleanVal = text.replace(/"/g, '""');
          return `"${cleanVal}"`;
        })
        .join(',');
    });

    const url = URL.createObjectURL(
      new Blob([[headers, ...rows].join('\n')], { type: 'text/csv;charset=utf-8' })
    );
    const link = document.createElement('a');
    link.href = url;
    link.setAttribute('download', `${exportFileName}_${new Date().toISOString().slice(0, 10)}.csv`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  return (
    <div className="w-full flex flex-col surface-card overflow-hidden">
      <div className="p-4 border-b border-border/60 flex justify-between items-center gap-4 bg-surface/50">
        <span className="text-xs font-medium text-muted">
          Showing {processedData.length} of {data.length} entries
        </span>
        <button
          onClick={handleExportCSV}
          disabled={processedData.length === 0}
          className="btn-primary py-1.5 px-3 disabled:opacity-40"
        >
          <Download size={14} />
          <span>Export CSV</span>
        </button>
      </div>

      <div
        className={`w-full overflow-x-auto overflow-y-auto ${maxHeight}`}
        role="region"
        aria-label="Table results"
        tabIndex={0}
      >
        <table className="w-full text-left border-collapse min-w-[600px]">
          <thead>
            <tr className="bg-surface/80 border-b border-border text-xs font-semibold text-muted uppercase tracking-wider sticky top-0 z-10">
              {columns.map((col) => (
                <th
                  key={col.key}
                  scope="col"
                  aria-sort={
                    sortKey === col.key
                      ? sortDir === 'asc'
                        ? 'ascending'
                        : 'descending'
                      : undefined
                  }
                  className="p-4 select-none"
                >
                  <div className="flex flex-col gap-2">
                    {col.sortable === true ? (
                      <button
                        type="button"
                        className="flex items-center gap-1.5 text-left hover:text-heading"
                        data-sort-key={col.key}
                        onClick={handleSortClick}
                      >
                        <span>{col.header}</span>
                        {sortKey === col.key && sortDir === 'asc' ? (
                          <ChevronUp size={14} aria-hidden="true" />
                        ) : (
                          <ChevronDown size={14} aria-hidden="true" />
                        )}
                      </button>
                    ) : (
                      <span>{col.header}</span>
                    )}

                    {col.filterable === true && (
                      <div>
                        {col.filterType === 'select' ? (
                          <select
                            aria-label={`Filter by ${col.header}`}
                            value={typeof filters[col.key] === 'string' ? filters[col.key] : ''}
                            onChange={(event) => handleFilterChange(col.key, event.target.value)}
                            className="field-input w-full px-2 py-1 text-[11px] font-medium text-heading"
                          >
                            <option value="">All</option>
                            {(col.filterOptions ?? autoFilterOptions[col.key] ?? []).map(
                              (option) => (
                                <option key={option} value={option}>
                                  {option}
                                </option>
                              )
                            )}
                          </select>
                        ) : (
                          <input
                            type="text"
                            aria-label={`Filter by ${col.header}`}
                            placeholder="Filter..."
                            value={typeof filters[col.key] === 'string' ? filters[col.key] : ''}
                            onChange={(event) => handleFilterChange(col.key, event.target.value)}
                            className="field-input w-full px-2 py-1 text-[11px] font-medium text-heading"
                          />
                        )}
                      </div>
                    )}
                  </div>
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-border/60 text-sm">
            {processedData.length === 0 ? (
              <tr>
                <td colSpan={columns.length} className="p-8 text-center text-muted">
                  <div className="flex flex-col items-center justify-center gap-2">
                    <span className="font-medium text-heading">{noDataMessage}</span>
                    <span className="text-xs opacity-75">
                      Try clearing filters or check back later
                    </span>
                  </div>
                </td>
              </tr>
            ) : (
              processedData.map((item, rowIndex) => (
                <tr
                  key={createRowKey(item, rowIndex)}
                  className="hover:bg-accent-bg/40 text-muted transition"
                >
                  {columns.map((col) => {
                    const value = item[col.key];
                    return (
                      <td key={col.key} className="p-4 align-middle">
                        <div
                          className={`truncate ${col.maxWidth ?? 'max-w-[200px]'}`}
                          title={
                            typeof value === 'object' && value !== null ? '' : String(value ?? '')
                          }
                        >
                          {col.render !== undefined ? col.render(value, item) : String(value ?? '')}
                        </div>
                      </td>
                    );
                  })}
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
