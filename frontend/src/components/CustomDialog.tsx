import { useEffect, useId, useRef } from 'react';

type CustomDialogProps = {
  isOpen: boolean;
  title: string;
  message: string;
  isConfirm?: boolean;
  onConfirm?: () => void;
  onClose: () => void;
};

export function CustomDialog({
  isOpen,
  title,
  message,
  isConfirm = false,
  onConfirm,
  onClose,
}: CustomDialogProps) {
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const contentId = useId();

  useEffect(() => {
    const node = dialog.current;
    if (isOpen && node && !node.open) node.showModal();
    if (!isOpen && node?.open === true) node.close();
  }, [isOpen]);

  return (
    <dialog
      ref={dialog}
      className="dialog-surface"
      aria-labelledby={titleId}
      aria-describedby={contentId}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
    >
      <h2 className="font-semibold text-lg text-heading" id={titleId}>
        {title}
      </h2>
      <p className="mt-2 text-sm text-muted" id={contentId}>
        {message}
      </p>
      <div className="mt-5 flex flex-wrap justify-end gap-2">
        <button type="button" onClick={onClose} className="btn-secondary">
          {isConfirm ? 'Cancel' : 'OK'}
        </button>
        {isConfirm && (
          <button
            type="button"
            className="btn-danger"
            onClick={() => {
              onConfirm?.();
              onClose();
            }}
          >
            Confirm
          </button>
        )}
      </div>
    </dialog>
  );
}
