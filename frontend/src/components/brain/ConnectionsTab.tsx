/**
 * Brain ▸ Connections: services connected over MCP.
 *
 * The list, the form that adds one, and the page of one service with what
 * each of its tools may do.
 */

import {
  useCallback,
  useEffect,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import {
  ExternalLink,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Loader2,
  Plug,
  Plus,
  RefreshCw,
  Trash2,
} from "lucide-react";
import {
  connectionsClient,
  DEFAULT_KEY_HEADER,
  type Connection,
  type ConnectionTool,
  type ToolPermission,
} from "@/api/connectionsClient";
import { SignInPanel } from "@/components/brain/SignInPanel";
import { SettingRow } from "@/components/brain/ToolsTab";
import { Button } from "@/components/ui/button";
import { fieldClass } from "@/components/ui/field";
import { LoadError } from "@/components/ui/LoadError";
import { PageError } from "@/components/ui/PageError";
import {
  EmptyState,
  SectionHeader,
  SegmentedControl,
  StatusDot,
  Switch,
} from "@/components/ui/primitives";
import { confirmDialog } from "@/lib/appDialogs";
import { errorText } from "@/lib/errorText";
import { formatRelative } from "@/lib/format";
import { cn } from "@/lib/utils";
import { useSettingsStore, useT } from "@/store/settingsStore";

const LONG_DESCRIPTION = 160;

function Status({ connection }: { connection: Connection }) {
  const t = useT();
  if (!connection.enabled)
    return <StatusDot label={t("connections.disabled")} />;
  return connection.error ? (
    <StatusDot tone="danger" label={t("connections.problem")} />
  ) : (
    <StatusDot tone="success" label={t("connections.connected")} />
  );
}

function Field({
  label,
  help,
  children,
}: {
  label: string;
  help?: string;
  children: ReactNode;
}) {
  return (
    <label className="flex flex-col gap-1.5 text-[12.5px] font-medium text-foreground">
      {label}
      {children}
      {help && (
        <span className="text-xs font-normal leading-relaxed text-muted-foreground">
          {help}
        </span>
      )}
    </label>
  );
}

/** The key, and the header it is sent in for the few services that need it. */
function KeyFields({
  secret,
  header,
  onSecret,
  onHeader,
  help,
}: {
  secret: string;
  header: string;
  onSecret: (value: string) => void;
  onHeader: (value: string) => void;
  help: string;
}) {
  const t = useT();
  const [advanced, setAdvanced] = useState(header !== DEFAULT_KEY_HEADER);
  return (
    <>
      <Field label={t("connections.key")} help={help}>
        <input
          type="password"
          dir="ltr"
          autoComplete="off"
          maxLength={8192}
          className={cn(fieldClass, "h-9 w-full")}
          value={secret}
          onChange={(event) => onSecret(event.target.value)}
        />
      </Field>
      <div>
        <Button
          variant="ghost"
          size="sm"
          className="-ms-3"
          aria-expanded={advanced}
          onClick={() => setAdvanced(!advanced)}
          type="button"
        >
          <ChevronDown
            className={cn("transition-transform", advanced && "rotate-180")}
          />
          {t("connections.advanced")}
        </Button>
        {advanced && (
          <div className="mt-3">
            <Field
              label={t("connections.header")}
              help={t("connections.headerHelp")}
            >
              <input
                dir="ltr"
                spellCheck={false}
                maxLength={64}
                className={cn(fieldClass, "h-9 w-full font-mono")}
                value={header}
                onChange={(event) => onHeader(event.target.value)}
              />
            </Field>
          </div>
        )}
      </div>
    </>
  );
}

function AddConnection({
  onAdded,
  onCancel,
}: {
  onAdded: (connection: Connection) => void;
  onCancel: () => void;
}) {
  const t = useT();
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [secret, setSecret] = useState("");
  const [header, setHeader] = useState(DEFAULT_KEY_HEADER);
  const [signingIn, setSigningIn] = useState(false);
  const language = useSettingsStore((state) => state.language);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const added = await connectionsClient.add({
        name: name.trim(),
        url: url.trim(),
        key: secret.trim() || null,
        key_header: header.trim() || DEFAULT_KEY_HEADER,
      });
      if (!("sign_in" in added)) return onAdded(added);
      setSigningIn(true);
    } catch (cause) {
      setError(errorText(cause, t("connections.addFailed")));
    }
    setBusy(false);
  };

  return (
    <form
      onSubmit={(event) => void submit(event)}
      className="flex w-full max-w-150 flex-col gap-5"
    >
      <div>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="-ms-2"
          onClick={onCancel}
        >
          <ChevronLeft className="rtl:rotate-180" />
          {t("connections.title")}
        </Button>
        <h2 className="mt-2 text-[18px] font-semibold tracking-[-0.01em] text-foreground">
          {t("connections.addTitle")}
        </h2>
        <p className="mt-1 text-[13.5px] leading-relaxed text-muted-foreground">
          {t("connections.addDescription")}
        </p>
      </div>
      <Field label={t("connections.name")}>
        <input
          autoFocus
          required
          disabled={signingIn}
          maxLength={80}
          dir="auto"
          className={cn(fieldClass, "h-9 w-full")}
          placeholder={t("connections.namePlaceholder")}
          value={name}
          onChange={(event) => setName(event.target.value)}
        />
      </Field>
      <Field
        label={t("connections.address")}
        help={t("connections.addressHelp")}
      >
        <input
          required
          disabled={signingIn}
          inputMode="url"
          dir="ltr"
          spellCheck={false}
          autoCapitalize="none"
          maxLength={2048}
          className={cn(fieldClass, "h-9 w-full")}
          placeholder="https://example.com/mcp"
          value={url}
          onChange={(event) => setUrl(event.target.value)}
        />
      </Field>
      {signingIn ? (
        <SignInPanel
          start={() =>
            connectionsClient.startSignIn({
              name: name.trim(),
              url: url.trim(),
              language,
            })
          }
          onDone={onAdded}
          onCancel={() => setSigningIn(false)}
        />
      ) : (
        <>
          <KeyFields
            secret={secret}
            header={header}
            onSecret={setSecret}
            onHeader={setHeader}
            help={t("connections.keyHelp")}
          />
          {error && (
            <p role="alert" className="text-[13px] text-danger">
              {error}
            </p>
          )}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={onCancel}>
              {t("workspace.cancel")}
            </Button>
            <Button
              type="submit"
              disabled={busy || !name.trim() || !url.trim()}
            >
              {busy && <Loader2 className="animate-spin" />}
              {t(busy ? "connections.connecting" : "connections.connect")}
            </Button>
          </div>
        </>
      )}
    </form>
  );
}

function ToolRow({
  tool,
  busy,
  onChange,
}: {
  tool: ConnectionTool;
  busy: boolean;
  onChange: (permission: ToolPermission) => void;
}) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const long =
    tool.description.length > LONG_DESCRIPTION ||
    tool.description.includes("\n");
  return (
    <li className="flex flex-wrap items-start gap-x-4 gap-y-3 py-4 sm:flex-nowrap">
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span
            dir="auto"
            className="align-interface min-w-0 break-words text-[13.5px] font-medium text-foreground"
          >
            {tool.title}
          </span>
          {tool.read_only && (
            <span className="rounded-md bg-secondary px-1.5 py-0.5 text-[11px] font-medium text-muted-foreground">
              {t("connections.readOnly")}
            </span>
          )}
          {tool.changed && (
            <span className="rounded-md bg-warning/15 px-1.5 py-0.5 text-[11px] font-medium text-foreground">
              {t("connections.changed")}
            </span>
          )}
        </div>
        {tool.title !== tool.name && (
          <code
            dir="ltr"
            className="mt-0.5 block break-all text-start text-[11.5px] text-muted-foreground rtl:text-end"
          >
            {tool.name}
          </code>
        )}
        {tool.description && (
          <p
            dir="auto"
            className={cn(
              "align-interface mt-1 whitespace-pre-wrap break-words text-[13px] leading-relaxed text-muted-foreground",
              long && !open && "line-clamp-2",
            )}
          >
            {tool.description}
          </p>
        )}
        {long && (
          <Button
            variant="ghost"
            size="xs"
            className="-ms-2.5 mt-1"
            aria-expanded={open}
            onClick={() => setOpen(!open)}
          >
            {t(open ? "connections.showLess" : "connections.showMore")}
          </Button>
        )}
      </div>
      <SegmentedControl
        className="shrink-0"
        ariaLabel={t("connections.permissionFor", { name: tool.title })}
        value={tool.permission}
        options={(["ask", "allowed", "off"] as const).map((value) => ({
          value,
          label: t(`connections.permission.${value}`),
          disabled: busy,
        }))}
        // Choosing "Ask first" again confirms that a change was seen.
        onChange={(permission) =>
          (permission !== tool.permission || tool.changed) &&
          onChange(permission)
        }
      />
    </li>
  );
}

function ConnectionDetail({
  connection,
  onChange,
  onRemoved,
  onOutdated,
  onBack,
}: {
  connection: Connection;
  onChange: (connection: Connection) => void;
  onRemoved: () => void;
  onOutdated: () => void;
  onBack: () => void;
}) {
  const t = useT();
  const [name, setName] = useState(connection.name);
  const [editingKey, setEditingKey] = useState(false);
  const [signingIn, setSigningIn] = useState(false);
  const language = useSettingsStore((state) => state.language);
  const [secret, setSecret] = useState("");
  const [header, setHeader] = useState(connection.key_header);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { id, tools } = connection;

  const run = async (what: string, action: () => Promise<Connection>) => {
    setBusy(what);
    setError(null);
    try {
      onChange(await action());
      return true;
    } catch (cause) {
      setError(errorText(cause, t("connections.saveFailed")));
      if (what === "permission") onOutdated();
      return false;
    } finally {
      setBusy(null);
    }
  };

  const permit = (chosen: ConnectionTool[], permission: ToolPermission) =>
    void run("permission", () =>
      connectionsClient.setPermission(
        id,
        chosen.map((tool) => tool.id),
        permission,
      ),
    );

  const saveName = async () => {
    const value = name.trim();
    if (!value || value === connection.name) return setName(connection.name);
    if (
      !(await run("name", () => connectionsClient.update(id, { name: value })))
    )
      setName(connection.name);
  };

  const saveKey = async (event: FormEvent) => {
    event.preventDefault();
    if (
      await run("key", () =>
        connectionsClient.changeKey(
          id,
          secret.trim() || null,
          header.trim() || DEFAULT_KEY_HEADER,
        ),
      )
    ) {
      setSecret("");
      setEditingKey(false);
    }
  };

  const remove = async () => {
    if (
      !(await confirmDialog(
        t("connections.removeConfirm", { name: connection.name }),
        { danger: true, confirmLabel: t("connections.remove") },
      ))
    )
      return;
    setBusy("remove");
    try {
      await connectionsClient.remove(id);
      onRemoved();
    } catch (cause) {
      setError(errorText(cause, t("connections.saveFailed")));
      setBusy(null);
    }
  };

  return (
    <div className="w-full max-w-190">
      <div className="mb-7">
        <Button variant="ghost" size="sm" className="-ms-2" onClick={onBack}>
          <ChevronLeft className="rtl:rotate-180" />
          {t("connections.title")}
        </Button>
        <div className="mt-2 flex items-start gap-3.5">
          <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary">
            <Plug className="h-5 w-5" />
          </span>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <h2
                dir="auto"
                className="align-interface min-w-0 break-words text-[18px] font-semibold tracking-[-0.01em] text-foreground"
              >
                {connection.name}
              </h2>
              <Status connection={connection} />
            </div>
            <p
              dir="ltr"
              className="mt-0.5 break-all text-start text-[13px] text-muted-foreground rtl:text-end"
            >
              {connection.url}
            </p>
          </div>
        </div>
      </div>

      {error && <PageError>{error}</PageError>}

      <div className="space-y-9">
        <section>
          <SectionHeader title={t("brain.tools.general")} />
          <div className="divide-y divide-border/50">
            <SettingRow
              label={t("connections.enabled")}
              help={t("connections.enabledHelp")}
            >
              <Switch
                checked={connection.enabled}
                disabled={busy !== null}
                label={t("connections.enabled")}
                onChange={(enabled) =>
                  void run("enabled", () =>
                    connectionsClient.update(id, { enabled }),
                  )
                }
              />
            </SettingRow>
            <SettingRow label={t("connections.name")}>
              <input
                aria-label={t("connections.name")}
                dir="auto"
                maxLength={80}
                className={cn(fieldClass, "h-9 w-45 sm:w-60")}
                value={name}
                onChange={(event) => setName(event.target.value)}
                onBlur={() => void saveName()}
                onKeyDown={(event) => {
                  if (event.key === "Enter") event.currentTarget.blur();
                }}
              />
            </SettingRow>
            <div className="py-3.5">
              <SettingRow
                className="py-0"
                label={t("connections.key")}
                help={t(
                  connection.has_key
                    ? "connections.hasKey"
                    : "connections.noKey",
                )}
              >
                {!editingKey && (
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => setEditingKey(true)}
                  >
                    {t(
                      connection.has_key
                        ? "connections.changeKey"
                        : "connections.addKey",
                    )}
                  </Button>
                )}
              </SettingRow>
              {editingKey && (
                <form
                  onSubmit={(event) => void saveKey(event)}
                  className="mt-4 flex flex-col gap-4"
                >
                  <KeyFields
                    secret={secret}
                    header={header}
                    onSecret={setSecret}
                    onHeader={setHeader}
                    help={t("connections.newKeyHelp")}
                  />
                  <div className="flex justify-end gap-2">
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      onClick={() => {
                        setEditingKey(false);
                        setSecret("");
                        setHeader(connection.key_header);
                      }}
                    >
                      {t("workspace.cancel")}
                    </Button>
                    <Button type="submit" size="sm" disabled={busy !== null}>
                      {busy === "key" && <Loader2 className="animate-spin" />}
                      {t("connections.saveKey")}
                    </Button>
                  </div>
                </form>
              )}
            </div>
            <div className="py-3.5">
              <SettingRow
                className="py-0"
                label={t("connections.signIn")}
                help={t(
                  connection.access_ended
                    ? "connections.signInEnded"
                    : connection.signed_in
                      ? "connections.signedIn"
                      : "connections.signInHelp",
                )}
              >
                {!signingIn && (
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={busy !== null}
                    onClick={() => setSigningIn(true)}
                  >
                    {t(
                      connection.signed_in
                        ? "connections.signInAgain"
                        : "connections.signInStart",
                    )}
                  </Button>
                )}
              </SettingRow>
              {signingIn && (
                <div className="mt-4">
                  <SignInPanel
                    start={() => connectionsClient.signInAgain(id, language)}
                    onDone={(changed) => {
                      setSigningIn(false);
                      onChange(changed);
                    }}
                    onCancel={() => setSigningIn(false)}
                  />
                </div>
              )}
            </div>
            {connection.repositories_url && (
              <SettingRow
                label={t("connections.repositories")}
                help={t("connections.repositoriesHelp")}
              >
                <Button asChild variant="outline" size="sm">
                  <a
                    href={connection.repositories_url}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    <ExternalLink />
                    {t("connections.chooseRepositories")}
                  </a>
                </Button>
              </SettingRow>
            )}
            <SettingRow
              label={t("connections.lastCheck")}
              help={
                connection.error
                  ? errorText(connection.error)
                  : t("connections.checkedAt", {
                      when: formatRelative(connection.checked_at),
                    })
              }
            >
              <Button
                variant="outline"
                size="sm"
                disabled={busy !== null}
                onClick={() =>
                  void run("check", () => connectionsClient.check(id))
                }
              >
                <RefreshCw className={cn(busy === "check" && "animate-spin")} />
                {t("connections.check")}
              </Button>
            </SettingRow>
          </div>
        </section>

        <section>
          <SectionHeader
            className="flex-wrap"
            title={t("connections.toolsTitle", { count: tools.length })}
            description={t("connections.toolsHelp")}
            actions={
              tools.length > 1 && (
                <>
                  <Button
                    variant="outline"
                    size="xs"
                    disabled={
                      busy !== null ||
                      tools.every((x) => x.permission === "ask" && !x.changed)
                    }
                    onClick={() => permit(tools, "ask")}
                  >
                    {t("connections.askAll")}
                  </Button>
                  <Button
                    variant="outline"
                    size="xs"
                    disabled={
                      busy !== null ||
                      tools.every((x) => x.permission === "off")
                    }
                    onClick={() => permit(tools, "off")}
                  >
                    {t("connections.offAll")}
                  </Button>
                </>
              )
            }
          />
          {tools.length ? (
            <ul className="divide-y divide-border/50">
              {tools.map((tool) => (
                <ToolRow
                  key={tool.name}
                  tool={tool}
                  busy={busy !== null}
                  onChange={(permission) => permit([tool], permission)}
                />
              ))}
            </ul>
          ) : (
            <p className="py-6 text-[13px] text-muted-foreground">
              {t("connections.noTools")}
            </p>
          )}
          {connection.skipped_tools > 0 && (
            <p className="mt-3 text-xs leading-relaxed text-muted-foreground">
              {t("connections.skipped", { count: connection.skipped_tools })}
            </p>
          )}
        </section>

        <div className="border-t border-border/60 pt-6">
          <Button
            variant="outline"
            className="text-danger"
            disabled={busy !== null}
            onClick={() => void remove()}
          >
            <Trash2 />
            {t("connections.remove")}
          </Button>
        </div>
      </div>
    </div>
  );
}

function ConnectionRow({
  connection,
  onOpen,
}: {
  connection: Connection;
  onOpen: () => void;
}) {
  const t = useT();
  const changed = connection.tools.filter((tool) => tool.changed).length;
  return (
    <button
      type="button"
      onClick={onOpen}
      className={cn(
        "group flex w-full items-center gap-3.5 rounded-lg px-3 py-3 text-start transition-colors hover:bg-surface-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60",
        !connection.enabled && "opacity-60",
      )}
    >
      <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-primary">
        <Plug className="h-4.5 w-4.5" />
      </span>
      <span className="min-w-0 flex-1">
        <span className="flex items-center gap-2.5">
          <span
            dir="auto"
            className="truncate text-[13.5px] font-medium text-foreground"
          >
            {connection.name}
          </span>
          <span className="shrink-0">
            <Status connection={connection} />
          </span>
        </span>
        <span className="mt-0.5 block truncate text-xs text-muted-foreground">
          {t("connections.toolsTitle", { count: connection.tools.length })}
          {changed > 0 &&
            ` · ${t("connections.changedCount", { count: changed })}`}
        </span>
      </span>
      <ChevronRight className="h-4 w-4 shrink-0 text-muted-foreground transition-colors group-hover:text-foreground rtl:rotate-180" />
    </button>
  );
}

export function ConnectionsTab({
  selected,
  onSelect,
}: {
  selected: string | null;
  onSelect: (id: string | null) => void;
}) {
  const t = useT();
  const [connections, setConnections] = useState<Connection[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);

  const load = useCallback(async () => {
    try {
      setConnections(await connectionsClient.list());
      setLoadError(null);
    } catch (cause) {
      setLoadError(errorText(cause));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  if (loadError)
    return <LoadError error={loadError} onRetry={() => void load()} />;
  if (!connections)
    return (
      <div className="flex items-center justify-center gap-2 py-12 text-[12.5px] text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" />
        {t("connections.loading")}
      </div>
    );

  const current = connections.find((item) => item.id === selected);
  if (current)
    return (
      <ConnectionDetail
        key={current.id}
        connection={current}
        onChange={(changed) =>
          setConnections((items) =>
            (items ?? []).map((item) =>
              item.id === changed.id ? changed : item,
            ),
          )
        }
        onRemoved={() => {
          setConnections(connections.filter((item) => item.id !== current.id));
          onSelect(null);
        }}
        onOutdated={() => void load()}
        onBack={() => onSelect(null)}
      />
    );

  if (adding)
    return (
      <AddConnection
        onCancel={() => setAdding(false)}
        onAdded={(added) => {
          setConnections([...connections, added]);
          setAdding(false);
          onSelect(added.id);
        }}
      />
    );

  const add = (
    <Button onClick={() => setAdding(true)}>
      <Plus />
      {t("connections.add")}
    </Button>
  );
  if (!connections.length)
    return (
      <EmptyState
        icon={<Plug />}
        title={t("connections.empty")}
        description={t("connections.emptyDescription")}
        action={add}
      />
    );
  return (
    <div className="flex flex-col">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-2xl flex-1 basis-80 text-[13px] leading-relaxed text-muted-foreground">
          {t("connections.description")}
        </p>
        {add}
      </div>
      <div className="divide-y divide-border/50">
        {connections.map((connection) => (
          <ConnectionRow
            key={connection.id}
            connection={connection}
            onOpen={() => onSelect(connection.id)}
          />
        ))}
      </div>
    </div>
  );
}
