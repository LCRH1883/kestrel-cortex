import { FolderOutlined } from "@ant-design/icons";
import { ListRow, PanelSection } from "@caseorg/ui/shell/parts";
import type { OutlookFolderSelection } from "./inboxFolderPreference";

export interface OutlookFolder {
  key: string;
  path: string;
  count: number;
}

export interface OutlookFolderAccount {
  account_id: number;
  name: string;
  mailbox: string;
  folders: OutlookFolder[];
}

export function OutlookInboxFolders({ accounts, selected, onSelect }: {
  accounts: OutlookFolderAccount[];
  selected?: OutlookFolderSelection;
  onSelect: (value?: OutlookFolderSelection) => void;
}) {
  return (
    <PanelSection title="Outlook folders">
      <ListRow title="All correspondence" selected={!selected} onClick={() => onSelect()} />
      {accounts.map((account) => (
        <div key={account.account_id}>
          <div className="note" style={{ margin: "4px 12px", overflowWrap: "anywhere" }}>
            {account.mailbox || account.name}
          </div>
          {account.folders.map((folder) => (
            <ListRow
              key={folder.key}
              aria-label={`${folder.path}, ${folder.count} messages`}
              title={<span title={folder.path}><FolderOutlined /> {folder.path}</span>}
              trailing={<span className="num muted">{folder.count}</span>}
              selected={selected?.account === String(account.account_id) && selected.key === folder.key}
              onClick={() => onSelect({ account: String(account.account_id), key: folder.key })}
            />
          ))}
        </div>
      ))}
    </PanelSection>
  );
}
