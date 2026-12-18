import React, { useState, useEffect, useMemo } from "react";
import { PageHeader } from "../ui/PageHeader";
import { Button } from "../ui/Button";
import { Badge } from "../ui/Badge";
import { DataTable, Column } from "../ui/DataTable";
import { Modal } from "../ui/Modal";
import { Prospect, ProspectStatus, ProspectSource, ProspectPaginationResponse } from "../../types";
import { fetchApi, invalidateApiCache } from "../../api-client";
import { ProspectEditorModal } from "./ProspectEditorModal";
import { ProspectImportModal } from "./ProspectImportModal";
import { ProspectCallModal } from "./ProspectCallModal";
import { ProspectDetailDrawer } from "./ProspectDetailDrawer";
import { toast } from "sonner";
import {
  Users,
  UserPlus,
  UploadCloud,
  Download,
  Search,
  Filter,
  RefreshCw,
  PhoneOutgoing,
  Edit2,
  Trash2,
  ShieldAlert,
  Tag,
  CheckSquare,
  Square,
  Sparkles,
  PhoneCall,
  SlidersHorizontal,
  ChevronLeft,
  ChevronRight,
  MoreVertical,
  Check,
  AlertTriangle,
  Folder,
  AlertCircle,
  FolderPlus,
  CheckCircle2
} from "lucide-react";

const STATUS_FILTERS: { value: string; label: string }[] = [
  { value: "all", label: "All Statuses" },
  { value: "New", label: "New" },
  { value: "Contacted", label: "Contacted" },
  { value: "Connected", label: "Connected" },
  { value: "Interested", label: "Interested" },
  { value: "Qualified", label: "Qualified" },
  { value: "Converted", label: "Converted" },
  { value: "Callback Requested", label: "Callback Requested" },
  { value: "Not Interested", label: "Not Interested" },
  { value: "Do Not Contact", label: "Do Not Contact (DNC)" },
];

import { useAuth } from "../../context/AuthContext";
import { hasPermission } from "../../utils/permissions";
export function ProspectsView() {
  const { user } = useAuth();
  const canImportContacts = true;
  const canDeleteContacts = true;
  const canUpdateContacts = true;
  const [prospects, setProspects] = useState<Prospect[]>([]);
  const [totalCount, setTotalCount] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);
  const [totalPages, setTotalPages] = useState(1);
  const [loading, setLoading] = useState(true);

  // Filters & Search
  const [searchTerm, setSearchTerm] = useState("");
  const [selectedStatus, setSelectedStatus] = useState<string>("all");
  const [selectedGroup, setSelectedGroup] = useState<string>("all");
  const [availableGroups, setAvailableGroups] = useState<string[]>([]);
  const [selectedSource, setSelectedSource] = useState<string>("all");
  const [sortBy, setSortBy] = useState<string>("created_at");
  const [sortOrder, setSortOrder] = useState<"asc" | "desc">("desc");

  // Selection for Bulk Actions
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [showBulkStatusModal, setShowBulkStatusModal] = useState(false);
  const [bulkTargetStatus, setBulkTargetStatus] = useState<ProspectStatus>("Interested");
  const [showBulkTagModal, setShowBulkTagModal] = useState(false);
  const [bulkTagText, setBulkTagText] = useState("");
  const [bulkTagAction, setBulkTagAction] = useState<"add" | "remove">("add");
  const [showBulkGroupModal, setShowBulkGroupModal] = useState(false);
  const [bulkTargetGroup, setBulkTargetGroup] = useState("");
  const [showBulkDeleteModal, setShowBulkDeleteModal] = useState(false);
  const [showCostEstimateModal, setShowCostEstimateModal] = useState(false);
  const [isEstimatingCost, setIsEstimatingCost] = useState(false);
  const [availableCallerNumbers, setAvailableCallerNumbers] = useState<string[]>([]);
  const [selectedCallerNumber, setSelectedCallerNumber] = useState<string>("");
  const [estimateTargetNumbers, setEstimateTargetNumbers] = useState<string[]>([]);
  const [costEstimateData, setCostEstimateData] = useState<{
    items: Array<{
      phone_number: string;
      line_type: string;
      line_type_label: string;
      price_per_minute: number;
      currency: string;
      carrier_route: string;
      source: string;
    }>;
    summary: {
      total_numbers: number;
      voip_count: number;
      mobile_count: number;
      landline_count: number;
      other_count: number;
      min_per_min: number;
      max_per_min: number;
      avg_per_min: number;
      estimated_1min_total: number;
      currency: string;
      pricing_source: string;
    };
  } | null>(null);

  // Delete Contact Group Modal States
  const [showDeleteGroupModal, setShowDeleteGroupModal] = useState(false);
  const [groupToDelete, setGroupToDelete] = useState("");
  const [groupDeleteAction, setGroupDeleteAction] = useState<"unassign" | "move" | "delete_contacts">("unassign");
  const [groupMoveTarget, setGroupMoveTarget] = useState("");
  const [isDeletingGroup, setIsDeletingGroup] = useState(false);

  // Modal / Drawer Active States
  const [editorModalOpen, setEditorModalOpen] = useState(false);

  // Organization-wide custom columns & visible dashboard columns
  const [orgCustomColumns, setOrgCustomColumns] = useState<{ key: string; label: string }[]>([]);
  const [visibleColumnKeys, setVisibleColumnKeys] = useState<string[] | null>(null);
  const [columnsMenuOpen, setColumnsMenuOpen] = useState(false);
  const [newColumnLabel, setNewColumnLabel] = useState("");

  useEffect(() => {
    let cancelled = false;
    fetchApi<{ custom_columns?: { key: string; label: string }[]; visible_columns?: string[] | null }>(
      "/prospects/columns/config"
    )
      .then((cfg) => {
        if (cancelled || !cfg) return;
        if (Array.isArray(cfg.custom_columns)) setOrgCustomColumns(cfg.custom_columns);
        if (Array.isArray(cfg.visible_columns)) setVisibleColumnKeys(cfg.visible_columns);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);

  const saveOrgColumnsConfig = async (
    nextCustom: { key: string; label: string }[],
    nextVisible: string[] | null
  ) => {
    setOrgCustomColumns(nextCustom);
    setVisibleColumnKeys(nextVisible);
    try {
      await fetchApi("/prospects/columns/config", {
        method: "PUT",
        body: JSON.stringify({
          custom_columns: nextCustom,
          visible_columns: nextVisible,
        }),
      });
    } catch {
      toast.error("Failed to save column settings.");
    }
  };

  const handleAddOrgCustomColumn = async (labelRaw: string) => {
    const label = labelRaw.trim();
    if (!label) return;
    const key = label.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "");
    if (!key) return;
    if (orgCustomColumns.some((c) => c.key === key)) {
      toast.info(`Column "${label}" already exists.`);
      return;
    }
    const nextCustom = [...orgCustomColumns, { key, label }];
    const currentVisible = visibleColumnKeys ?? columns.map((c) => c.key);
    const nextVisible = currentVisible.includes(key) ? currentVisible : [...currentVisible, key];
    setNewColumnLabel("");
    await saveOrgColumnsConfig(nextCustom, nextVisible);
    toast.success(`Added column "${label}" for your organization.`);
  };
  const [editingProspect, setEditingProspect] = useState<Prospect | null>(null);

  const [importModalOpen, setImportModalOpen] = useState(false);

  const [callModalOpen, setCallModalOpen] = useState(false);
  const [callingProspect, setCallingProspect] = useState<Prospect | null>(null);

  const [detailDrawerOpen, setDetailDrawerOpen] = useState(false);
  const [viewingProspect, setViewingProspect] = useState<Prospect | null>(null);

  const [deleteModalOpen, setDeleteModalOpen] = useState(false);
  const [deletingProspect, setDeletingProspect] = useState<Prospect | null>(null);

  // Loading States for Action Modals & Operations
  const [isDeletingSingle, setIsDeletingSingle] = useState(false);
  const [isBulkDeleting, setIsBulkDeleting] = useState(false);
  const [isBulkUpdatingStatus, setIsBulkUpdatingStatus] = useState(false);
  const [isBulkUpdatingTags, setIsBulkUpdatingTags] = useState(false);
  const [isBulkUpdatingGroup, setIsBulkUpdatingGroup] = useState(false);

  useEffect(() => {
    fetchDistinctGroups();
  }, []);

  useEffect(() => {
    loadProspects();
  }, [page, pageSize, selectedStatus, selectedGroup, selectedSource, sortBy, sortOrder]);

  const fetchDistinctGroups = async () => {
    try {
      const res = await fetchApi<{ groups: string[] }>("/prospects/groups");
      if (res && Array.isArray(res.groups)) {
        const cleaned = Array.from(new Set(res.groups.map((g) => g.trim()).filter(Boolean))).sort();
        setAvailableGroups(cleaned);
      }
    } catch {}
  };

  const loadProspects = async () => {
    try {
      setLoading(true);
      const params = new URLSearchParams();
      if (searchTerm.trim()) params.append("search", searchTerm.trim());
      if (selectedStatus !== "all") params.append("status", selectedStatus);
      if (selectedGroup !== "all") params.append("group_name", selectedGroup);
      if (selectedSource !== "all") params.append("source", selectedSource);
      params.append("page", String(page));
      params.append("page_size", String(pageSize));
      params.append("sort_by", sortBy);
      params.append("sort_order", sortOrder);

      const res = await fetchApi<ProspectPaginationResponse>(`/prospects?${params.toString()}`);
      setProspects(res.items || []);
      setTotalCount(res.total || 0);
      setTotalPages(res.total_pages || 1);

      // Refresh authoritative groups list in background
      fetchDistinctGroups();
    } catch (err: any) {
      toast.error(err.message || "Failed to load prospects.");
    } finally {
      setLoading(false);
    }
  };

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setSelectedIds([]); // a new search is a new list: do not keep hidden rows selected for bulk actions
    setPage(1);
    loadProspects();
  };

  const [isSelectingAll, setIsSelectingAll] = useState(false);

  // Header checkbox works on the rows of the CURRENT page only and ADDS to (or removes from) the selection,
  // so rows ticked on other pages stay selected while you move between pages.
  const handleToggleSelectAll = () => {
    const pageIds = prospects.map((p) => p.id);
    const chosen = new Set(selectedIds);
    const pageFullySelected = pageIds.length > 0 && pageIds.every((id) => chosen.has(id));
    if (pageFullySelected) {
      setSelectedIds(selectedIds.filter((id) => !pageIds.includes(id)));
    } else {
      setSelectedIds(Array.from(new Set([...selectedIds, ...pageIds])));
    }
  };

  // "Select all N contacts": every contact matching the current filters, across all pages.
  const handleSelectAllMatching = async () => {
    setIsSelectingAll(true);
    try {
      const everything = await fetchAllProspects(true);
      setSelectedIds(everything.map((p) => p.id));
    } catch (err: any) {
      toast.error(err?.message || "Could not select all contacts.");
    } finally {
      setIsSelectingAll(false);
    }
  };

  const handleToggleSelectOne = (id: string) => {
    if (selectedIds.includes(id)) {
      setSelectedIds(selectedIds.filter((item) => item !== id));
    } else {
      setSelectedIds([...selectedIds, id]);
    }
  };

  // Bulk Operations
  const handleExecuteBulkStatus = async () => {
    try {
      setIsBulkUpdatingStatus(true);
      const res = await fetchApi<{ updated_count: number }>("/prospects/bulk/status", {
        method: "POST",
        body: JSON.stringify({
          prospect_ids: selectedIds,
          status: bulkTargetStatus,
        }),
      });
      toast.success(`Updated status for ${res.updated_count} contacts.`);
      setShowBulkStatusModal(false);
      setSelectedIds([]);
      invalidateApiCache("/prospects");
      loadProspects();
    } catch (err: any) {
      toast.error(err.message || "Bulk status update failed.");
    } finally {
      setIsBulkUpdatingStatus(false);
    }
  };

  const handleExecuteBulkTags = async () => {
    const tagList = bulkTagText.split(",").map((t) => t.trim()).filter(Boolean);
    if (tagList.length === 0) {
      toast.error("Please enter at least one tag.");
      return;
    }
    try {
      setIsBulkUpdatingTags(true);
      const res = await fetchApi<{ updated_count: number }>("/prospects/bulk/tags", {
        method: "POST",
        body: JSON.stringify({
          prospect_ids: selectedIds,
          tags: tagList,
          action: bulkTagAction,
        }),
      });
      toast.success(`Updated tags for ${res.updated_count} contacts.`);
      setShowBulkTagModal(false);
      setBulkTagText("");
      setSelectedIds([]);
      invalidateApiCache("/prospects");
      loadProspects();
    } catch (err: any) {
      toast.error(err.message || "Bulk tag update failed.");
    } finally {
      setIsBulkUpdatingTags(false);
    }
  };

  const handleExecuteBulkGroup = async () => {
    try {
      setIsBulkUpdatingGroup(true);
      const res = await fetchApi<{ updated_count: number; group_name?: string }>("/prospects/bulk/group", {
        method: "POST",
        body: JSON.stringify({
          prospect_ids: selectedIds,
          group_name: bulkTargetGroup.trim() || undefined,
        }),
      });
      toast.success(`Updated group for ${res.updated_count} contacts.`);
      setShowBulkGroupModal(false);
      setBulkTargetGroup("");
      setSelectedIds([]);
      invalidateApiCache("/prospects");
      loadProspects();
      fetchDistinctGroups();
    } catch (err: any) {
      toast.error(err.message || "Bulk group update failed.");
    } finally {
      setIsBulkUpdatingGroup(false);
    }
  };

  const handleExecuteBulkDelete = async () => {
    try {
      setIsBulkDeleting(true);
      const res = await fetchApi<{ deleted_count: number }>("/prospects/bulk/delete", {
        method: "POST",
        body: JSON.stringify({
          prospect_ids: selectedIds,
        }),
      });
      toast.success(`Deleted ${res.deleted_count} contacts.`);
      setShowBulkDeleteModal(false);
      setSelectedIds([]);
      invalidateApiCache("/prospects");
      loadProspects();
    } catch (err: any) {
      toast.error(err.message || "Bulk delete failed.");
    } finally {
      setIsBulkDeleting(false);
    }
  };

  const handleExecuteDeleteGroup = async () => {
    if (!groupToDelete) return;
    try {
      setIsDeletingGroup(true);
      const res = await fetchApi<{
        deleted_group: string;
        action: string;
        target_group?: string;
        affected_contacts: number;
      }>(`/prospects/groups/delete?group_name=${encodeURIComponent(groupToDelete)}`, {
        method: "POST",
        body: JSON.stringify({
          action: groupDeleteAction,
          target_group_name: groupDeleteAction === "move" ? groupMoveTarget.trim() || undefined : undefined,
        }),
      });

      if (groupDeleteAction === "unassign") {
        toast.success(`Removed group "${groupToDelete}". Preserved ${res.affected_contacts} contacts in your list.`);
      } else if (groupDeleteAction === "move") {
        toast.success(`Moved ${res.affected_contacts} contacts to "${groupMoveTarget}".`);
      } else {
        toast.success(`Deleted group "${groupToDelete}" and removed ${res.affected_contacts} contacts.`);
      }

      setShowDeleteGroupModal(false);
      setAvailableGroups((prev) => prev.filter((g) => g !== groupToDelete));
      if (selectedGroup === groupToDelete) {
        setSelectedGroup("all");
      }
      setGroupToDelete("");
      setGroupMoveTarget("");
      setGroupDeleteAction("unassign");
      invalidateApiCache("/prospects");
      await Promise.all([loadProspects(), fetchDistinctGroups()]);
    } catch (err: any) {
      toast.error(err.message || "Failed to delete contact group.");
    } finally {
      setIsDeletingGroup(false);
    }
  };

  const handleDeleteSingle = async () => {
    if (!deletingProspect) return;
    try {
      setIsDeletingSingle(true);
      await fetchApi(`/prospects/${deletingProspect.id}`, { method: "DELETE" });
      toast.success(`Contact "${deletingProspect.full_name}" deleted.`);
      setDeleteModalOpen(false);
      setDeletingProspect(null);
      if (viewingProspect?.id === deletingProspect.id) {
        setDetailDrawerOpen(false);
        setViewingProspect(null);
      }
      invalidateApiCache("/prospects");
      loadProspects();
    } catch (err: any) {
      toast.error(err.message || "Failed to delete contact.");
    } finally {
      setIsDeletingSingle(false);
    }
  };

  const [isExporting, setIsExporting] = useState(false);

  // Loads every contact (all pages), not just the page on screen. With `useFilters` the search/status/group/source
  // filters currently applied on screen are kept; without it the whole contact list is returned.
  const fetchAllProspects = async (useFilters: boolean): Promise<Prospect[]> => {
    const all: Prospect[] = [];
    const exportPageSize = 1000; // the API maximum
    for (let pageNo = 1; pageNo <= 500; pageNo++) {
      const params = new URLSearchParams();
      if (useFilters) {
        if (searchTerm.trim()) params.append("search", searchTerm.trim());
        if (selectedStatus !== "all") params.append("status", selectedStatus);
        if (selectedGroup !== "all") params.append("group_name", selectedGroup);
        if (selectedSource !== "all") params.append("source", selectedSource);
      }
      params.append("page", String(pageNo));
      params.append("page_size", String(exportPageSize));
      params.append("sort_by", sortBy);
      params.append("sort_order", sortOrder);
      const res = await fetchApi<ProspectPaginationResponse>(`/prospects?${params.toString()}`);
      const items = res?.items || [];
      all.push(...items);
      if (items.length === 0 || pageNo >= (res?.total_pages || 1)) break;
    }
    return all;
  };

  // Export: ticked contacts when some are selected, otherwise EVERY contact matching the current filters
  // (all pages, not only the page being viewed).
  const handleExportCSV = async () => {
    if (isExporting) return;
    setIsExporting(true);
    let exportRows: Prospect[] = [];
    try {
      if (selectedIds.length > 0) {
        const wanted = new Set(selectedIds);
        exportRows = (await fetchAllProspects(false)).filter((p) => wanted.has(p.id));
      } else {
        exportRows = await fetchAllProspects(true);
      }
    } catch (err: any) {
      toast.error(err?.message || "Could not load contacts to export.");
      setIsExporting(false);
      return;
    }
    setIsExporting(false);
    if (exportRows.length === 0) {
      toast.error("No contacts to export.");
      return;
    }
    const headers = [
      "ID",
      "Full Name",
      "First Name",
      "Last Name",
      "Phone",
      "Normalized Phone",
      "Email",
      "Company",
      "Job Title",
      "Industry",
      "Website",
      "Status",
      "Source",
      "Tags",
      "Total Calls",
      "Last Contacted",
      "Notes",
    ];
    const rows = [headers.join(",")];

    for (const p of exportRows) {
      const r = [
        p.id,
        `"${(p.full_name || "").replace(/"/g, '""')}"`,
        `"${(p.first_name || "").replace(/"/g, '""')}"`,
        `"${(p.last_name || "").replace(/"/g, '""')}"`,
        `"${(p.phone_number || "").replace(/"/g, '""')}"`,
        `"${(p.normalized_phone || "").replace(/"/g, '""')}"`,
        `"${(p.email || "").replace(/"/g, '""')}"`,
        `"${(p.company || "").replace(/"/g, '""')}"`,
        `"${(p.job_title || "").replace(/"/g, '""')}"`,
        `"${(p.industry || "").replace(/"/g, '""')}"`,
        `"${(p.website || "").replace(/"/g, '""')}"`,
        `"${p.status}"`,
        `"${p.source}"`,
        `"${(p.tags || []).join(";")}"`,
        p.total_calls || 0,
        p.last_contacted_at || "",
        `"${(p.notes || "").replace(/"/g, '""')}"`,
      ];
      rows.push(r.join(","));
    }

    const blob = new Blob([rows.join("\n")], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `contacts_export_${new Date().toISOString().slice(0, 10)}.csv`;
    a.click();
    URL.revokeObjectURL(url);
    toast.success(`Exported ${exportRows.length} contact${exportRows.length === 1 ? "" : "s"}.`);
    fetchApi("/activity/event", { method: "POST", body: JSON.stringify({ event: "export_contacts_csv" }) }).catch(() => {});
  };

  const getStatusBadge = (st: string) => {
    switch (st) {
      case "Qualified":
        return <Badge variant="success">Qualified</Badge>;
      case "Converted":
        return <Badge variant="success">Converted</Badge>;
      case "Interested":
        return <Badge variant="success">Interested</Badge>;
      case "Connected":
        return <Badge variant="primary">{st}</Badge>;
      case "Not Interested":
        return <Badge variant="neutral">Not Interested</Badge>;
      case "Callback Requested":
        return <Badge variant="warning">{st}</Badge>;
      case "Do Not Contact":
        return (
          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-semibold bg-rose-500/10 text-rose-600 dark:text-rose-400 border border-rose-500/30">
            <ShieldAlert className="w-3 h-3" />
            <span>DNC</span>
          </span>
        );
      case "Invalid":
        return <Badge variant="danger">{st}</Badge>;
      default:
        return <Badge variant="neutral">{st}</Badge>;
    }
  };

  const columns: Column<Prospect>[] = useMemo(
    () => [
      {
        key: "select",
        header: (
          <input
            type="checkbox"
            checked={prospects.length > 0 && prospects.every((p) => selectedIds.includes(p.id))}
            ref={(el) => {
              if (el) {
                const onPage = prospects.filter((p) => selectedIds.includes(p.id)).length;
                el.indeterminate = onPage > 0 && onPage < prospects.length;
              }
            }}
            onChange={handleToggleSelectAll}
            title="Select or clear every contact on this page"
            className="rounded border-[var(--color-border)] text-[var(--color-primary)] focus:ring-[var(--color-primary)] cursor-pointer"
          />
        ),
        render: (row: Prospect) => (
          <input
            type="checkbox"
            checked={selectedIds.includes(row.id)}
            onChange={() => handleToggleSelectOne(row.id)}
            onClick={(e) => e.stopPropagation()}
            className="rounded border-[var(--color-border)] text-[var(--color-primary)] focus:ring-[var(--color-primary)] cursor-pointer"
          />
        ),
        className: "w-8 text-center",
      },
      {
        key: "contact",
        header: "Full Name",
        render: (row: Prospect) => (
          <div
            onClick={() => {
              setViewingProspect(row);
              setDetailDrawerOpen(true);
            }}
            className="flex items-center gap-2.5 cursor-pointer group"
          >
            <div className="w-7 h-7 rounded-full bg-[var(--color-primary-light)] text-[var(--color-primary)] font-semibold flex items-center justify-center text-xs uppercase shrink-0">
              {row.full_name ? row.full_name.charAt(0) : "C"}
            </div>
            <div className="min-w-0">
              <div className="font-semibold text-xs text-[var(--color-heading)] group-hover:text-[var(--color-primary)] transition-colors truncate">
                {row.full_name || `${row.first_name || ""} ${row.last_name || ""}`.trim() || "Unnamed Contact"}
              </div>
              {row.company && (
                <div className="text-[11px] text-[var(--color-muted)] truncate">
                  {row.company}
                </div>
              )}
            </div>
          </div>
        ),
      },
      {
        key: "phone",
        header: "Phone Number",
        render: (row: Prospect) => (
          <div className="font-mono text-xs text-[var(--color-heading)]">
            {row.phone_number}
          </div>
        ),
      },
      {
        key: "email",
        header: "Email",
        render: (row: Prospect) => (
          <div className="text-xs text-[var(--color-muted)] truncate max-w-56" title={row.email || undefined}>
            {row.email || "—"}
          </div>
        ),
      },
      {
        key: "tags",
        header: "Contact Group",
        render: (row: Prospect) => {
          const displayGroup = row.group_name || (row.tags && row.tags.length > 0 ? row.tags[0] : null);
          return displayGroup ? (
            <div className="flex items-center gap-1.5 max-w-48 truncate group/grp">
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-[11px] bg-[var(--color-surface-muted)] text-[var(--color-heading)] font-medium border border-[var(--color-border)] truncate">
                <Folder className="w-3 h-3 text-[var(--color-primary)] shrink-0" />
                <span className="truncate">{displayGroup}</span>
              </span>
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  setGroupToDelete(displayGroup);
                  setGroupDeleteAction("unassign");
                  setGroupMoveTarget("");
                  setShowDeleteGroupModal(true);
                }}
                title={`Delete or reassign group "${displayGroup}"`}
                className="opacity-0 group-hover/grp:opacity-100 p-0.5 text-[var(--color-muted)] hover:text-rose-600 transition-opacity rounded cursor-pointer"
              >
                <Trash2 className="w-3 h-3" />
              </button>
            </div>
          ) : (
            <span className="text-[10px] text-[var(--color-muted)] opacity-50">—</span>
          );
        },
      },
      {
        key: "status",
        header: "Status",
        render: (row: Prospect) => getStatusBadge(row.status),
      },
      {
        key: "calls",
        header: "Calls",
        render: (row: Prospect) => (
          <div className="text-center">
            <span className="px-1.5 py-0.5 rounded text-[11px] font-mono font-medium bg-[var(--color-surface-muted)] text-[var(--color-heading)]">
              {row.total_calls}
            </span>
          </div>
        ),
        className: "text-center w-16",
      },
      ...orgCustomColumns.map((col) => ({
        key: col.key,
        header: col.label,
        render: (row: Prospect) => (
          <span className="text-xs text-[var(--color-heading)]">
            {row.custom_fields?.[col.key] !== undefined && row.custom_fields?.[col.key] !== null && String(row.custom_fields[col.key]).trim() !== ""
              ? String(row.custom_fields[col.key])
              : "—"}
          </span>
        ),
      })),
      {
        key: "actions",
        header: "Actions",
        render: (row: Prospect) => (
          <div className="flex items-center justify-end gap-1" onClick={(e) => e.stopPropagation()}>
            <Button
              variant="outline"
              size="sm"
              disabled={row.is_dnc || row.status === "Do Not Contact"}
              onClick={() => {
                setCallingProspect(row);
                setCallModalOpen(true);
              }}
              title={row.is_dnc ? "Do Not Contact active" : "Call with AI Voice Agent"}
              aria-label="Call contact"
              className="cursor-pointer min-w-8 h-8"
            >
              <PhoneOutgoing className="w-3 h-3 text-[var(--color-primary)]" />
            </Button>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                setEditingProspect(row);
                setEditorModalOpen(true);
              }}
              title="Edit contact"
              aria-label="Edit contact"
              disabled={!canUpdateContacts}
              className="cursor-pointer min-w-8 h-8"
            >
              <Edit2 className="w-3 h-3 text-[var(--color-muted)]" />
            </Button>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                setDeletingProspect(row);
                setDeleteModalOpen(true);
              }}
              title="Delete contact"
              aria-label="Delete contact"
              disabled={!canDeleteContacts}
              className="cursor-pointer min-w-8 h-8 text-[var(--color-muted)] hover:text-rose-500"
            >
              <Trash2 className="w-3 h-3" />
            </Button>
          </div>
        ),
        className: "text-right w-24",
      },
    ],
    [prospects, selectedIds, orgCustomColumns]
  );

  const displayedColumns = useMemo(() => {
    if (!visibleColumnKeys) return columns;
    return columns.filter(
      (col) => col.key === "select" || col.key === "actions" || visibleColumnKeys.includes(col.key)
    );
  }, [columns, visibleColumnKeys]);

  return (
    <div className="space-y-4 text-left">
      {/* Header Bar */}
      <PageHeader
        title="Contacts &amp; Leads"
        // description="Unified contact registry, custom attributes, Do-Not-Contact compliance, and AI calling integration."
        actions={
          <div className="flex flex-wrap items-center gap-2 relative">
            <div className="relative">
              <Button
                variant="outline"
                size="sm"
                onClick={() => setColumnsMenuOpen((prev) => !prev)}
                leftIcon={<SlidersHorizontal className="w-3.5 h-3.5" />}
              >
                Columns
              </Button>
              {columnsMenuOpen && (
                <div className="absolute right-0 mt-2 w-72 rounded-lg bg-[var(--color-surface)] border border-[var(--color-border)] shadow-xl p-3 z-50 space-y-3">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-bold text-[var(--color-heading)] uppercase tracking-wider">
                      Dashboard Columns
                    </span>
                    <button
                      type="button"
                      onClick={() => setColumnsMenuOpen(false)}
                      className="text-xs text-[var(--color-muted)] hover:text-[var(--color-heading)] cursor-pointer"
                    >
                      Done
                    </button>
                  </div>
                  <div className="max-h-52 overflow-y-auto space-y-1.5 pr-1">
                    {columns
                      .filter((c) => c.key !== "select" && c.key !== "actions")
                      .map((col) => {
                        const isChecked = !visibleColumnKeys || visibleColumnKeys.includes(col.key);
                        const labelText = typeof col.header === "string" ? col.header : col.key;
                        return (
                          <label
                            key={col.key}
                            className="flex items-center justify-between gap-2 text-xs text-[var(--color-heading)] py-1 px-1.5 rounded hover:bg-[var(--color-surface-muted)] cursor-pointer"
                          >
                            <span className="flex items-center gap-2 truncate">
                              <input
                                type="checkbox"
                                checked={isChecked}
                                onChange={() => {
                                  const allKeys = columns
                                    .filter((c) => c.key !== "select" && c.key !== "actions")
                                    .map((c) => c.key);
                                  const current = visibleColumnKeys ?? allKeys;
                                  const next = isChecked
                                    ? current.filter((k) => k !== col.key)
                                    : [...current, col.key];
                                  saveOrgColumnsConfig(orgCustomColumns, next);
                                }}
                                className="rounded border-[var(--color-border)] text-[var(--color-primary)]"
                              />
                              <span className="truncate">{labelText}</span>
                            </span>
                          </label>
                        );
                      })}
                  </div>
                  <div className="pt-2 border-t border-[var(--color-border)] space-y-1.5">
                    <span className="text-[10px] font-semibold text-[var(--color-muted)] uppercase tracking-wider">
                      Add Custom Column (Org-wide)
                    </span>
                    <div className="flex items-center gap-1.5">
                      <input
                        type="text"
                        value={newColumnLabel}
                        onChange={(e) => setNewColumnLabel(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") {
                            e.preventDefault();
                            handleAddOrgCustomColumn(newColumnLabel);
                          }
                        }}
                        placeholder="e.g. Birthdate, City..."
                        className="flex-1 px-2 py-1 text-xs rounded border border-[var(--color-border)] bg-[var(--color-surface-muted)] text-[var(--color-heading)] focus:outline-none focus:border-[var(--color-primary)]"
                      />
                      <Button
                        type="button"
                        variant="primary"
                        size="sm"
                        onClick={() => handleAddOrgCustomColumn(newColumnLabel)}
                      >
                        Add
                      </Button>
                    </div>
                  </div>
                </div>
              )}
            </div>
            <Button
              variant="outline"
              size="sm"
              onClick={handleExportCSV}
              disabled={!canImportContacts}
              isLoading={isExporting}
              leftIcon={<Download className="w-3.5 h-3.5" />}
            >
              {selectedIds.length > 0 ? `Export selected (${selectedIds.length})` : `Export all (${totalCount})`}
            </Button>
            <Button
              variant="outline"
              size="sm"
              onClick={() => setImportModalOpen(true)}
              disabled={!canImportContacts}
              leftIcon={<UploadCloud className="w-3.5 h-3.5" />}
            >
              Import
            </Button>
            <Button
              variant="primary"
              size="sm"
              onClick={() => {
                setEditingProspect(null);
                setEditorModalOpen(true);
              }}
              
              leftIcon={<UserPlus className="w-3.5 h-3.5" />}
            >
              Add Contact
            </Button>
          </div>
        }
      />

      {/* Search, Filter & Bulk Actions Bar */}
      <div className="space-y-2">
        <div className="p-3 rounded-[var(--radius-main,0.375rem)] bg-[var(--color-surface)] border border-[var(--color-border)] flex flex-col md:flex-row items-center justify-between gap-3 shadow-2xs">
          {/* Search Form */}
          <form onSubmit={handleSearchSubmit} className="flex-1 w-full md:w-auto flex items-center gap-2">
            <div className="relative flex-1">
              <Search className="w-3.5 h-3.5 text-[var(--color-muted)] absolute left-2.5 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                placeholder="Search by name, phone, email, company, notes... (press Enter)"
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
                className="w-full pl-8 pr-2.5 py-1.5 rounded-[var(--radius-main,0.375rem)] border border-[var(--color-border)] bg-[var(--color-surface-muted)] text-xs text-[var(--color-heading)] focus:outline-hidden focus:ring-1 focus:ring-[var(--color-primary)]"
              />
            </div>
          </form>

          {/* Filters */}
          <div className="flex flex-wrap items-center gap-2 w-full md:w-auto justify-end">
            {/* Contact Group / List Filter */}
            <div className="flex items-center gap-1.5">
              <select
                value={selectedGroup}
                onChange={(e) => {
                  setSelectedGroup(e.target.value);
                  setSelectedIds([]);
                  setPage(1);
                }}
                className="px-2.5 py-1.5 rounded-[var(--radius-main,0.375rem)] border border-[var(--color-border)] bg-[var(--color-surface-muted)] text-xs text-[var(--color-heading)] font-medium"
              >
                <option value="all">All Contact Groups</option>
                {availableGroups.map((grp) => (
                  <option key={grp} value={grp}>
                    {grp}
                  </option>
                ))}
              </select>

              {selectedGroup !== "all" && (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => {
                    setGroupToDelete(selectedGroup);
                    setGroupDeleteAction("unassign");
                    setGroupMoveTarget("");
                    setShowDeleteGroupModal(true);
                  }}
                  className="inline-flex items-center gap-1.5 whitespace-nowrap text-xs text-rose-600 hover:text-rose-700 hover:bg-rose-50 dark:hover:bg-rose-950/30 border-rose-200 dark:border-rose-900 h-[30px] px-2"
                  title={`Delete or reassign group "${selectedGroup}"`}
                >
                  <Trash2 className="w-3.5 h-3.5 shrink-0" />
                  <span>Delete Group</span>
                </Button>
              )}
            </div>

            <select
              value={selectedStatus}
              onChange={(e) => {
                setSelectedStatus(e.target.value);
                setSelectedIds([]);
                setPage(1);
              }}
              className="px-2.5 py-1.5 rounded-[var(--radius-main,0.375rem)] border border-[var(--color-border)] bg-[var(--color-surface-muted)] text-xs text-[var(--color-heading)]"
            >
              {STATUS_FILTERS.map((s) => (
                <option key={s.value} value={s.value}>
                  {s.label}
                </option>
              ))}
            </select>

            <select
              value={selectedSource}
              onChange={(e) => {
                setSelectedSource(e.target.value);
                setSelectedIds([]);
                setPage(1);
              }}
              className="px-2.5 py-1.5 rounded-[var(--radius-main,0.375rem)] border border-[var(--color-border)] bg-[var(--color-surface-muted)] text-xs text-[var(--color-heading)]"
            >
              <option value="all">All Sources</option>
              <option value="Manual">Manual</option>
              <option value="CSV Import">CSV Import</option>
              <option value="API">API</option>
              <option value="Campaign">Campaign</option>
              <option value="Inbound Call">Inbound Call</option>
            </select>

            <Button
              variant="ghost"
              size="sm"
              onClick={loadProspects}
              title="Refresh contacts"
              leftIcon={<RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />}
            >
              Refresh
            </Button>
          </div>
        </div>

        {/* Sticky Bulk Selection Bar */}
        {selectedIds.length > 0 && (
          <div className="p-2.5 rounded-[var(--radius-main,0.375rem)] bg-[var(--color-primary-light)] border border-[var(--color-primary)]/30 flex items-center justify-between gap-3 text-xs">
            <div className="flex items-center gap-2">
              <span className="font-semibold text-[var(--color-primary)]">
                {selectedIds.length} contact{selectedIds.length > 1 ? "s" : ""} selected
              </span>
              {totalCount > selectedIds.length && (
                <button
                  type="button"
                  disabled={isSelectingAll}
                  onClick={handleSelectAllMatching}
                  className="text-[11px] font-semibold text-[var(--color-primary)] hover:underline cursor-pointer disabled:opacity-50"
                >
                  {isSelectingAll ? "Selecting..." : `Select all ${totalCount} contacts`}
                </button>
              )}
              <button
                type="button"
                onClick={() => setSelectedIds([])}
                className="text-[11px] text-[var(--color-muted)] hover:underline cursor-pointer"
              >
                Clear selection
              </button>
            </div>

            <div className="flex items-center gap-2">
              <Button
                variant="outline"
                size="sm"
                onClick={() => setShowBulkGroupModal(true)}
                disabled={!canUpdateContacts}
                leftIcon={<Folder className="w-3 h-3 text-[var(--color-primary)]" />}
              >
                Assign Group
              </Button>
              <Button
                variant="outline"
                size="sm"
                disabled={isEstimatingCost}
                onClick={async () => {
                  const selectedNumbers = prospects
                    .filter((p) => selectedIds.includes(p.id))
                    .map((p) => p.normalized_phone || p.phone_number)
                    .filter(Boolean);
                  if (selectedNumbers.length === 0) {
                    toast.error("No phone numbers found for selected contacts.");
                    return;
                  }
                  setEstimateTargetNumbers(selectedNumbers);
                  setIsEstimatingCost(true);
                  setShowCostEstimateModal(true);
                  try {
                    let callerNums = availableCallerNumbers;
                    let activeCaller = selectedCallerNumber;
                    if (callerNums.length === 0) {
                      const [cfg, fetched] = await Promise.all([
                        fetchApi<{ phone_number?: string } | null>("/twilio/configuration").catch(() => null),
                        fetchApi<string[]>("/twilio/fetch-numbers", { method: "POST", body: JSON.stringify({}) }).catch(() => []),
                      ]);
                      const merged = Array.from(new Set([...(cfg?.phone_number ? [cfg.phone_number] : []), ...(Array.isArray(fetched) ? fetched : [])]));
                      callerNums = merged;
                      setAvailableCallerNumbers(merged);
                      if (!activeCaller && merged.length > 0) {
                        activeCaller = cfg?.phone_number || merged[0];
                        setSelectedCallerNumber(activeCaller);
                      }
                    }
                    const res = await fetchApi<any>("/twilio/estimate-numbers", {
                      method: "POST",
                      body: JSON.stringify({
                        phone_numbers: selectedNumbers,
                        caller_number: activeCaller || undefined,
                      }),
                    });
                    setCostEstimateData(res);
                  } catch (err: any) {
                    toast.error(err?.message || "Could not estimate number costs.");
                    setShowCostEstimateModal(false);
                  } finally {
                    setIsEstimatingCost(false);
                  }
                }}
              >
                {isEstimatingCost ? "Checking..." : "Check Cost / VoIP"}
              </Button>
              <Button
                variant="outline"
                size="sm"
                onClick={() => setShowBulkStatusModal(true)}
                disabled={!canUpdateContacts}
              >
                Change Status
              </Button>
              <Button
                variant="danger"
                size="sm"
                onClick={() => setShowBulkDeleteModal(true)}
                disabled={!canDeleteContacts}
                leftIcon={<Trash2 className="w-3 h-3" />}
              >
                Delete ({selectedIds.length})
              </Button>
            </div>
          </div>
        )}
      </div>

      {/* Main Data Table */}
      <DataTable
        columns={displayedColumns}
        data={prospects}
        isLoading={loading}
        emptyTitle="No contacts found"
        emptyDescription="Import contacts via CSV or click 'Add Contact' to create your first contact."
      />

      {/* Pagination Footer */}
      <div className="p-3 bg-[var(--color-surface)] border border-[var(--color-border)] rounded-[var(--radius-main,0.375rem)] flex items-center justify-between text-xs text-[var(--color-muted)]">
        <div>
          Showing <strong>{prospects.length}</strong> of <strong>{totalCount}</strong> contacts
        </div>

        <div className="flex items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            disabled={page <= 1}
            onClick={() => setPage((p) => Math.max(1, p - 1))}
            leftIcon={<ChevronLeft className="w-3 h-3" />}
          >
            Previous
          </Button>
          <span className="px-2 text-xs font-semibold text-[var(--color-heading)]">
            Page {page} of {totalPages}
          </span>
          <Button
            variant="outline"
            size="sm"
            disabled={page >= totalPages}
            onClick={() => setPage((p) => p + 1)}
            rightIcon={<ChevronRight className="w-3 h-3" />}
          >
            Next
          </Button>
        </div>
      </div>

      {/* Modals & Drawers */}
      <ProspectEditorModal
        isOpen={editorModalOpen}
        onClose={() => {
          setEditorModalOpen(false);
          setEditingProspect(null);
        }}
        prospect={editingProspect}
        availableGroups={availableGroups}
        onSaved={() => loadProspects()}
        orgCustomColumns={orgCustomColumns}
        onAddCustomColumn={handleAddOrgCustomColumn}
      />

      <ProspectImportModal
        isOpen={importModalOpen}
        onClose={() => setImportModalOpen(false)}
        onImportComplete={() => loadProspects()}
      />

      <ProspectCallModal
        isOpen={callModalOpen}
        onClose={() => {
          setCallModalOpen(false);
          setCallingProspect(null);
        }}
        prospect={callingProspect}
        onCallInitiated={() => loadProspects()}
      />

      <ProspectDetailDrawer
        isOpen={detailDrawerOpen}
        onClose={() => {
          setDetailDrawerOpen(false);
          setViewingProspect(null);
        }}
        prospect={viewingProspect}
        onEdit={(p) => {
          setEditingProspect(p);
          setEditorModalOpen(true);
        }}
        onDelete={(p) => {
          setDeletingProspect(p);
          setDeleteModalOpen(true);
        }}
        onCall={(p) => {
          setCallingProspect(p);
          setCallModalOpen(true);
        }}
        onProspectUpdated={(updated) => {
          setViewingProspect(updated);
          loadProspects();
        }}
      />

      {/* Single Delete Modal */}
      <Modal
        isOpen={deleteModalOpen}
        onClose={() => {
          if (isDeletingSingle) return;
          setDeleteModalOpen(false);
          setDeletingProspect(null);
        }}
        title="Delete Contact Confirmation"
        maxWidth="sm"
      >
        <div className="space-y-3 text-xs text-left">
          <p className="text-[var(--color-muted)] leading-relaxed">
            Are you sure you want to permanently delete{" "}
            <strong className="text-[var(--color-heading)]">{deletingProspect?.full_name}</strong>? This action cannot be undone.
          </p>
          <div className="flex items-center justify-end gap-2 pt-2 border-t border-[var(--color-border)]">
            <Button variant="ghost" size="sm" disabled={isDeletingSingle} onClick={() => setDeleteModalOpen(false)}>
              Cancel
            </Button>
            <Button variant="danger" size="sm" isLoading={isDeletingSingle} disabled={isDeletingSingle} onClick={handleDeleteSingle}>
              Delete Contact
            </Button>
          </div>
        </div>
      </Modal>

      {/* Bulk Status Modal */}
      <Modal
        isOpen={showBulkStatusModal}
        onClose={() => {
          if (isBulkUpdatingStatus) return;
          setShowBulkStatusModal(false);
        }}
        title="Bulk Update Status"
        maxWidth="sm"
      >
        <div className="space-y-3 text-xs text-left">
          <p className="text-[var(--color-muted)]">
            Update the lifecycle status for <strong>{selectedIds.length}</strong> selected contacts:
          </p>
          <select
            value={bulkTargetStatus}
            onChange={(e) => setBulkTargetStatus(e.target.value as ProspectStatus)}
            className="w-full px-2.5 py-1.5 rounded-[var(--radius-main,0.375rem)] border border-[var(--color-border)] bg-[var(--color-surface)] text-xs text-[var(--color-heading)]"
          >
            {STATUS_FILTERS.filter((s) => s.value !== "all").map((s) => (
              <option key={s.value} value={s.value}>
                {s.label}
              </option>
            ))}
          </select>
          <div className="flex items-center justify-end gap-2 pt-2 border-t border-[var(--color-border)]">
            <Button variant="ghost" size="sm" disabled={isBulkUpdatingStatus} onClick={() => setShowBulkStatusModal(false)}>
              Cancel
            </Button>
            <Button variant="primary" size="sm" isLoading={isBulkUpdatingStatus} disabled={isBulkUpdatingStatus} onClick={handleExecuteBulkStatus}>
              Apply Status
            </Button>
          </div>
        </div>
      </Modal>

      {/* Bulk Group Modal */}
      <Modal
        isOpen={showBulkGroupModal}
        onClose={() => {
          if (isBulkUpdatingGroup) return;
          setShowBulkGroupModal(false);
        }}
        title="Assign Contact Group"
        maxWidth="sm"
      >
        <div className="space-y-3 text-xs text-left">
          <p className="text-[var(--color-muted)]">
            Assign or move <strong>{selectedIds.length}</strong> selected contacts into a group:
          </p>

          <div className="space-y-2">
            {availableGroups.length > 0 && (
              <div>
                <label className="block text-[11px] font-semibold text-[var(--color-muted)] mb-1">
                  Choose Existing Group:
                </label>
                <select
                  value={bulkTargetGroup}
                  onChange={(e) => setBulkTargetGroup(e.target.value)}
                  className="w-full px-2.5 py-1.5 rounded-[var(--radius-main,0.375rem)] border border-[var(--color-border)] bg-[var(--color-surface)] text-xs text-[var(--color-heading)]"
                >
                  <option value="">-- Select an existing group --</option>
                  {availableGroups.map((grp) => (
                    <option key={grp} value={grp}>
                      {grp}
                    </option>
                  ))}
                </select>
              </div>
            )}

            <div>
              <label className="block text-[11px] font-semibold text-[var(--color-muted)] mb-1">
                Or Enter / Create Group Name:
              </label>
              <input
                type="text"
                placeholder="e.g. Q3 Inbound Priority"
                value={bulkTargetGroup}
                onChange={(e) => setBulkTargetGroup(e.target.value)}
                className="w-full px-2.5 py-1.5 rounded-[var(--radius-main,0.375rem)] border border-[var(--color-border)] bg-[var(--color-surface)] text-xs text-[var(--color-heading)]"
              />
            </div>
          </div>

          <div className="flex items-center justify-end gap-2 pt-2 border-t border-[var(--color-border)]">
            <Button variant="ghost" size="sm" disabled={isBulkUpdatingGroup} onClick={() => setShowBulkGroupModal(false)}>
              Cancel
            </Button>
            <Button
              variant="primary"
              size="sm"
              isLoading={isBulkUpdatingGroup}
              disabled={!bulkTargetGroup.trim() || isBulkUpdatingGroup}
              onClick={handleExecuteBulkGroup}
            >
              Assign to Group
            </Button>
          </div>
        </div>
      </Modal>

      {/* Number Line-Type & Cost Estimate Modal */}
      <Modal
        isOpen={showCostEstimateModal}
        onClose={() => setShowCostEstimateModal(false)}
        title="Number Line Type & Call Cost Estimate"
        maxWidth="lg"
      >
        <div className="space-y-4 text-xs text-left">
          {availableCallerNumbers.length > 0 && (
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 p-2.5 rounded-lg border border-[var(--color-border)] bg-[var(--color-surface-muted)]">
              <label className="text-[11px] font-semibold text-[var(--color-heading)] whitespace-nowrap">
                Call From Number (Origination):
              </label>
              <select
                value={selectedCallerNumber}
                disabled={isEstimatingCost}
                onChange={async (e) => {
                  const nextCaller = e.target.value;
                  setSelectedCallerNumber(nextCaller);
                  if (estimateTargetNumbers.length === 0) return;
                  setIsEstimatingCost(true);
                  try {
                    const res = await fetchApi<any>("/twilio/estimate-numbers", {
                      method: "POST",
                      body: JSON.stringify({
                        phone_numbers: estimateTargetNumbers,
                        caller_number: nextCaller || undefined,
                      }),
                    });
                    setCostEstimateData(res);
                  } catch (err: any) {
                    toast.error(err?.message || "Could not re-estimate costs.");
                  } finally {
                    setIsEstimatingCost(false);
                  }
                }}
                className="px-2.5 py-1.5 text-xs font-mono rounded-md border border-[var(--color-border)] bg-[var(--color-surface)] text-[var(--color-heading)]"
              >
                {availableCallerNumbers.map((num) => (
                  <option key={num} value={num}>
                    {num}
                  </option>
                ))}
              </select>
            </div>
          )}

          {isEstimatingCost && !costEstimateData ? (
            <div className="py-8 text-center text-[var(--color-muted)]">Checking line types and carrier rates...</div>
          ) : costEstimateData ? (
            <>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
                <div className="p-2.5 rounded-lg border border-[var(--color-border)] bg-[var(--color-surface-muted)]">
                  <div className="text-[10px] text-[var(--color-muted)]">VoIP</div>
                  <div className="text-base font-bold text-emerald-600">{costEstimateData.summary.voip_count}</div>
                </div>
                <div className="p-2.5 rounded-lg border border-[var(--color-border)] bg-[var(--color-surface-muted)]">
                  <div className="text-[10px] text-[var(--color-muted)]">Mobile</div>
                  <div className="text-base font-bold text-amber-600">{costEstimateData.summary.mobile_count}</div>
                </div>
                <div className="p-2.5 rounded-lg border border-[var(--color-border)] bg-[var(--color-surface-muted)]">
                  <div className="text-[10px] text-[var(--color-muted)]">Local / Landline</div>
                  <div className="text-base font-bold text-blue-600">{costEstimateData.summary.landline_count}</div>
                </div>
                <div className="p-2.5 rounded-lg border border-[var(--color-border)] bg-[var(--color-surface-muted)]">
                  <div className="text-[10px] text-[var(--color-muted)]">Est. 1-min Total</div>
                  <div className="text-base font-bold text-[var(--color-heading)]">
                    ${costEstimateData.summary.estimated_1min_total.toFixed(2)} {costEstimateData.summary.currency}
                  </div>
                </div>
              </div>

              <div className="max-h-64 overflow-y-auto border border-[var(--color-border)] rounded-lg">
                <table className="w-full text-left text-xs border-collapse">
                  <thead>
                    <tr className="bg-[var(--color-surface-muted)] border-b border-[var(--color-border)] text-[var(--color-muted)]">
                      <th className="py-2 px-3">Phone Number</th>
                      <th className="py-2 px-3">Type</th>
                      <th className="py-2 px-3">Route</th>
                      <th className="py-2 px-3 text-right">Est. / min</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[var(--color-border)]">
                    {costEstimateData.items.map((item) => (
                      <tr key={item.phone_number}>
                        <td className="py-2 px-3 font-mono text-[11px]">{item.phone_number}</td>
                        <td className="py-2 px-3">
                          <span className={`px-2 py-0.5 rounded text-[10px] font-semibold border ${
                            item.line_type === "voip"
                              ? "bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/40 dark:text-emerald-300 dark:border-emerald-800"
                              : item.line_type === "mobile"
                              ? "bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-950/40 dark:text-amber-300 dark:border-amber-800"
                              : "bg-blue-50 text-blue-700 border-blue-200 dark:bg-blue-950/40 dark:text-blue-300 dark:border-blue-800"
                          }`}>
                            {item.line_type_label}
                          </span>
                        </td>
                        <td className="py-2 px-3 text-[var(--color-muted)]">{item.carrier_route}</td>
                        <td className="py-2 px-3 text-right font-mono font-semibold">${item.price_per_minute.toFixed(4)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <p className="text-[11px] text-[var(--color-muted)]">
                Shows your account&apos;s live outbound PSTN carrier rate ({costEstimateData.summary.pricing_source === "twilio_pricing_api" ? "exact carrier Pricing API" : costEstimateData.summary.pricing_source === "mixed" ? "partly estimated — some rates are approximate" : "prefix estimate"}). Answered calls &amp; voicemails bill in 1-minute carrier increments. AI Voice Engine (~$0.056/min) is separate.
              </p>
            </>
          ) : null}
          <div className="flex justify-end pt-2 border-t border-[var(--color-border)]">
            <Button variant="outline" size="sm" onClick={() => setShowCostEstimateModal(false)}>
              Close
            </Button>
          </div>
        </div>
      </Modal>

      {/* Bulk Delete Modal */}
      <Modal
        isOpen={showBulkDeleteModal}
        onClose={() => {
          if (isBulkDeleting) return;
          setShowBulkDeleteModal(false);
        }}
        title="Bulk Delete Contacts"
        maxWidth="sm"
      >
        <div className="space-y-3 text-xs text-left">
          <p className="text-[var(--color-muted)] leading-relaxed">
            Are you sure you want to delete <strong>{selectedIds.length}</strong> selected contacts? This action is permanent.
          </p>
          <div className="flex items-center justify-end gap-2 pt-2 border-t border-[var(--color-border)]">
            <Button variant="ghost" size="sm" disabled={isBulkDeleting} onClick={() => setShowBulkDeleteModal(false)}>
              Cancel
            </Button>
            <Button variant="danger" size="sm" isLoading={isBulkDeleting} disabled={isBulkDeleting} onClick={handleExecuteBulkDelete}>
              Delete {selectedIds.length} Contacts
            </Button>
          </div>
        </div>
      </Modal>

      {/* Delete Contact Group Modal with Contact Reassignment / Deletion Options */}
      <Modal
        isOpen={showDeleteGroupModal}
        onClose={() => {
          if (isDeletingGroup) return;
          setShowDeleteGroupModal(false);
        }}
        title={`Delete Contact Group: "${groupToDelete}"`}
        maxWidth="md"
      >
        <div className="space-y-4 text-xs text-left">
          <div className="p-3 rounded-lg bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800 text-amber-800 dark:text-amber-300 space-y-1">
            <p className="font-semibold flex items-center gap-1.5 text-xs">
              <AlertCircle className="w-4 h-4 shrink-0 text-amber-600 dark:text-amber-400" />
              <span>What would you like to do with contacts in "{groupToDelete}"?</span>
            </p>
            <p className="text-[11px] leading-relaxed opacity-90">
              Select whether to keep your contacts, move them to another group, or permanently delete them from Contacts & Leads:
            </p>
          </div>

          <div className="space-y-2.5">
            {/* Option 1: Unassign (Keep Contacts) */}
            <label
              className={`flex items-start gap-3 p-3 rounded-xl border cursor-pointer transition-all ${
                groupDeleteAction === "unassign"
                  ? "border-[var(--color-primary)] bg-[var(--color-primary)]/5 shadow-2xs"
                  : "border-[var(--color-border)] hover:bg-[var(--color-surface-muted)]"
              }`}
            >
              <input
                type="radio"
                name="groupDeleteAction"
                value="unassign"
                checked={groupDeleteAction === "unassign"}
                onChange={() => setGroupDeleteAction("unassign")}
                className="mt-0.5 text-[var(--color-primary)] focus:ring-[var(--color-primary)]"
              />
              <div className="space-y-0.5">
                <div className="font-semibold text-[var(--color-heading)] flex items-center gap-1.5">
                  <span>Keep contacts (Remove from this group)</span>
                  <span className="text-[10px] px-1.5 py-0.2 rounded font-normal bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300">
                    Recommended
                  </span>
                </div>
                <p className="text-[11px] text-[var(--color-muted)] leading-relaxed">
                  Removes the group tag from contacts, but safely preserves all contacts in your Contacts & Leads list.
                </p>
              </div>
            </label>

            {/* Option 2: Move Contacts to Another Group */}
            <label
              className={`flex items-start gap-3 p-3 rounded-xl border cursor-pointer transition-all ${
                groupDeleteAction === "move"
                  ? "border-[var(--color-primary)] bg-[var(--color-primary)]/5 shadow-2xs"
                  : "border-[var(--color-border)] hover:bg-[var(--color-surface-muted)]"
              }`}
            >
              <input
                type="radio"
                name="groupDeleteAction"
                value="move"
                checked={groupDeleteAction === "move"}
                onChange={() => setGroupDeleteAction("move")}
                className="mt-0.5 text-[var(--color-primary)] focus:ring-[var(--color-primary)]"
              />
              <div className="space-y-2 flex-1">
                <div>
                  <div className="font-semibold text-[var(--color-heading)]">Move contacts to another group</div>
                  <p className="text-[11px] text-[var(--color-muted)] leading-relaxed">
                    Reassign all contacts from "{groupToDelete}" into a different existing or new group.
                  </p>
                </div>

                {groupDeleteAction === "move" && (
                  <div className="space-y-2 pt-1">
                    {availableGroups.filter((g) => g !== groupToDelete).length > 0 && (
                      <div>
                        <label className="block text-[11px] font-semibold text-[var(--color-muted)] mb-1">
                          Select Target Group:
                        </label>
                        <select
                          value={groupMoveTarget}
                          onChange={(e) => setGroupMoveTarget(e.target.value)}
                          className="w-full px-2.5 py-1.5 rounded-[var(--radius-main,0.375rem)] border border-[var(--color-border)] bg-[var(--color-surface)] text-xs text-[var(--color-heading)]"
                        >
                          <option value="">-- Choose existing group --</option>
                          {availableGroups
                            .filter((g) => g !== groupToDelete)
                            .map((grp) => (
                              <option key={grp} value={grp}>
                                {grp}
                              </option>
                            ))}
                        </select>
                      </div>
                    )}
                    <div>
                      <label className="block text-[11px] font-semibold text-[var(--color-muted)] mb-1">
                        Or Create New Group Name:
                      </label>
                      <input
                        type="text"
                        placeholder="e.g. Q4 Priority Leads"
                        value={groupMoveTarget}
                        onChange={(e) => setGroupMoveTarget(e.target.value)}
                        className="w-full px-2.5 py-1.5 rounded-[var(--radius-main,0.375rem)] border border-[var(--color-border)] bg-[var(--color-surface)] text-xs text-[var(--color-heading)]"
                      />
                    </div>
                  </div>
                )}
              </div>
            </label>

            {/* Option 3: Delete Contacts Permanently */}
            <label
              className={`flex items-start gap-3 p-3 rounded-xl border cursor-pointer transition-all ${
                groupDeleteAction === "delete_contacts"
                  ? "border-rose-500 bg-rose-500/5 shadow-2xs"
                  : "border-[var(--color-border)] hover:bg-[var(--color-surface-muted)]"
              }`}
            >
              <input
                type="radio"
                name="groupDeleteAction"
                value="delete_contacts"
                checked={groupDeleteAction === "delete_contacts"}
                onChange={() => setGroupDeleteAction("delete_contacts")}
                className="mt-0.5 text-rose-600 focus:ring-rose-500"
              />
              <div className="space-y-0.5">
                <div className="font-semibold text-rose-600 dark:text-rose-400 flex items-center gap-1.5">
                  <span>Permanently delete all contacts in this group</span>
                  <span className="text-[10px] px-1.5 py-0.2 rounded font-normal bg-rose-100 text-rose-800 dark:bg-rose-950/60 dark:text-rose-300">
                    Destructive
                  </span>
                </div>
                <p className="text-[11px] text-[var(--color-muted)] leading-relaxed">
                  Deletes this group AND permanently removes all associated contacts from Contacts & Leads.
                </p>
              </div>
            </label>
          </div>

          <div className="flex items-center justify-end gap-2 pt-3 border-t border-[var(--color-border)]">
            <Button variant="ghost" size="sm" disabled={isDeletingGroup} onClick={() => setShowDeleteGroupModal(false)}>
              Cancel
            </Button>
            <Button
              variant={groupDeleteAction === "delete_contacts" ? "danger" : "primary"}
              size="sm"
              isLoading={isDeletingGroup}
              disabled={isDeletingGroup || (groupDeleteAction === "move" && !groupMoveTarget.trim())}
              onClick={handleExecuteDeleteGroup}
              className="inline-flex items-center gap-1.5 whitespace-nowrap"
            >
              {groupDeleteAction === "delete_contacts" ? (
                <>
                  <Trash2 className="w-3.5 h-3.5 shrink-0" />
                  <span>Delete Group & Contacts</span>
                </>
              ) : groupDeleteAction === "move" ? (
                <>
                  <FolderPlus className="w-3.5 h-3.5 shrink-0" />
                  <span>Move & Delete Group</span>
                </>
              ) : (
                <>
                  <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />
                  <span>Keep Contacts & Delete Group</span>
                </>
              )}
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
