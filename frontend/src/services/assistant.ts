export type ResultRecord = {
  id: string;
  name: string;
  kind?: 'product';
  package?: string;
  price?: string | number;
  seller?: string | null;
  image_url?: string | null;
  stock?: number;
  status?: string;
  quantity?: number;
};

export type Choice = [label: string, value: string];

export type AssistantEvent =
  | { type: 'response'; text: string; records?: ResultRecord[]; choices?: Choice[] }
  | { type: 'permission_request'; summary: string; confirmation_id: string }
  | { type: 'error'; text: string; status: number };

export type ConversationMessage = {
  role: 'user' | 'assistant';
  content: string;
  confirmation_id?: string | null;
  records?: ResultRecord[];
  choices?: Choice[];
};
