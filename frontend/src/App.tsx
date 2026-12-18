import React, { useState, useEffect } from "react";
import {
  BrowserRouter,
  Routes,
  Route,
  Navigate,
  useLocation,
  useNavigate
} from "react-router-dom";
import { AuthProvider, useAuth } from "./context/AuthContext";
import { ThemeProvider, useTheme } from "./context/ThemeContext";
import { LoginPage } from "./components/LoginPage";
import { TermsModal } from "./components/TermsModal";
import { AdminPanel } from "./components/AdminPanel";
import { SuperAdminPanel } from "./components/SuperAdminPanel";
import { DashboardView } from "./components/DashboardView";
import { RoleDashboardPage } from "./components/dashboards/RoleDashboardPage";
import { TelephonySettingsView } from "./components/TelephonySettingsView";
import { ThemeStudioView } from "./components/ThemeStudioView";
import { VoiceAgentView } from "./components/VoiceAgentView";
import { AIAgentDialerView } from "./components/AIAgentDialerView";
import { AgentManagementView } from "./components/AgentManagementView";
import { BusinessProfileView } from "./components/BusinessProfileView";
import { ProspectsView } from "./components/prospects/ProspectsView";
import { CampaignsView } from "./components/campaigns/CampaignsView";
import { LeadIntelligenceView } from "./components/lead-intelligence/LeadIntelligenceView";
import { UsageDashboardView } from "./components/UsageDashboardView";
import { LowCreditBanner } from "./components/LowCreditBanner";
import { HeaderCreditWidget } from "./components/HeaderCreditWidget";
import { CreditExhaustedModal } from "./components/CreditExhaustedModal";
import { OrgCreditStatus } from "./types";
import { fetchApi } from "./api-client";
import {
  Sidebar,
  NavTab,
  TAB_ROUTE_MAP,
  ROUTE_TAB_MAP,
  getTabRoute,
  parseActiveTabFromPath
} from "./components/Sidebar";
import { LoadingState } from "./components/ui/LoadingState";
import { Modal } from "./components/ui/Modal";
import { Button } from "./components/ui/Button";
import { Toaster, toast } from "sonner";
import {
  Menu,
  PhoneCall,
  PhoneOutgoing,
  Bot,
  Megaphone,
  Sliders,
  Palette,
  Users,
  UserCheck,
  ShieldAlert,
  Building2,
  AlertCircle,
  Save,
  Sparkles,
  Coins,
  LayoutDashboard
} from "lucide-react";

function MainContent() {
  const { user, isLoading: isAuthLoading, isAdmin, isSuperAdmin, sessionError, retrySession } = useAuth();
  const { draftTheme } = useTheme();
  const location = useLocation();
  const navigate = useNavigate();

  const [activeDialerAgentId, setActiveDialerAgentId] = useState<string | null>(null);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);

  // Unsaved Editor Changes Global Interception State (Agents & Campaigns)
  const [isAgentEditorDirty, setIsAgentEditorDirty] = useState(false);
  const [isCampaignEditorDirty, setIsCampaignEditorDirty] = useState(false);
  const [saveDraftFn, setSaveDraftFn] = useState<(() => Promise<void>) | null>(null);
  const [discardDraftFn, setDiscardDraftFn] = useState<(() => void) | null>(null);
  const [pendingTargetRoute, setPendingTargetRoute] = useState<string | null>(null);
  const [showNavConfirmModal, setShowNavConfirmModal] = useState(false);
  const [navConfirmSource, setNavConfirmSource] = useState<"agent" | "campaign">("agent");

  // Real-time Organization Credit Status for Alert Banners & Header Pill
  const [creditStatus, setCreditStatus] = useState<OrgCreditStatus | null>(null);
  const [showCreditExhaustedModal, setShowCreditExhaustedModal] = useState(false);
  const [creditExhaustedMessage, setCreditExhaustedMessage] = useState<string | null>(null);

  useEffect(() => {
    if (user) {
      fetchApi<OrgCreditStatus>("/credits/my-org")
        .then((res) => setCreditStatus(res))
        .catch(() => {});
    }
  }, [user, location.pathname]);

  // Global listener for credit limit exceeded errors
  useEffect(() => {
    const handleCreditExhausted = (e: any) => {
      const msg = e?.detail?.message;
      if (msg) {
        setCreditExhaustedMessage(msg);
      }
      setShowCreditExhaustedModal(true);
    };
    window.addEventListener("credit-limit-exceeded", handleCreditExhausted);
    return () => {
      window.removeEventListener("credit-limit-exceeded", handleCreditExhausted);
    };
  }, []);

  // User authorized organization ID
  const userOrgId = user?.organization_id || "default";

  // Parse active NavTab, urlOrgId, and subRoute from browser path
  const { activeTab: resolvedTab, urlOrgId, subRoute } = parseActiveTabFromPath(location.pathname);
  const activeTab: NavTab = resolvedTab;

  // Effective organization context: SuperAdmin viewing /:orgId/... is honored; otherwise userOrgId
  const effectiveOrgId = (isSuperAdmin && urlOrgId) ? urlOrgId : userOrgId;

  // 1. Security Tenant Mismatch Guard:
  // If a non-superadmin user visits a URL with an orgId that does NOT match their authorized organization,
  // or visits a legacy flat route (e.g. /campaigns), automatically redirect to their authorized scoped workspace.
  useEffect(() => {
    if (location.pathname === "/terms") return;
    if (user && !isSuperAdmin) {
      if (urlOrgId && urlOrgId !== user.organization_id) {
        toast.error("Access restricted: Redirected to your authorized organization workspace.");
        const safeTarget = getTabRoute(activeTab, user.organization_id);
        navigate(safeTarget, { replace: true });
      } else if (!urlOrgId && location.pathname !== "/" && activeTab !== "superadmin") {
        // Upgrade legacy flat route /campaigns -> /:myOrg/campaigns
        const upgradedTarget = getTabRoute(activeTab, user.organization_id);
        navigate(upgradedTarget, { replace: true });
      }
    }
  }, [user, urlOrgId, isSuperAdmin, location.pathname, activeTab]);

  const handleTabSelect = (tab: NavTab) => {
    const targetRoute = getTabRoute(tab, effectiveOrgId);
    if (activeTab === "voice_agent" && isAgentEditorDirty && tab !== "voice_agent") {
      setNavConfirmSource("agent");
      setPendingTargetRoute(targetRoute);
      setShowNavConfirmModal(true);
    } else if (activeTab === "campaigns" && isCampaignEditorDirty && tab !== "campaigns") {
      setNavConfirmSource("campaign");
      setPendingTargetRoute(targetRoute);
      setShowNavConfirmModal(true);
    } else {
      navigate(targetRoute);
    }
  };

  // Public legal route accessible before and after sign-in
  if (location.pathname === "/terms") {
    return (
      <>
        <LoginPage />
        <TermsModal isOpen onClose={() => navigate("/")} />
      </>
    );
  }

  // When verifying auth session
  if (isAuthLoading) {
    return (
      <LoadingState
        fullPage
        message="Loading workspace session..."
        subMessage="Signing into your voice workspace"
        size="md"
      />
    );
  }

  // The saved sign-in is still there but the server did not answer (restarting, or waking up): offer a retry, not the sign-in page
  if (!user && sessionError) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-[var(--color-background)] p-6">
        <div className="max-w-sm text-center space-y-4">
          <h1 className="text-lg font-semibold text-[var(--color-heading)]">Can't reach the server</h1>
          <p className="text-sm text-[var(--color-muted)]">
            Your sign-in is saved. The server did not respond yet, which usually means it is restarting or waking up.
          </p>
          <button
            onClick={retrySession}
            className="px-4 py-2 rounded-md bg-[var(--color-primary)] text-white text-sm font-medium cursor-pointer"
          >
            Try again
          </button>
        </div>
      </div>
    );
  }

  if (!user) {
    return <LoginPage />;
  }

  // Guard tab access based on role
  let currentTab = activeTab;
  if (currentTab === "superadmin" && !isSuperAdmin) {
    currentTab = "dashboard";
  } else if ((currentTab === "admin" || currentTab === "theme" || currentTab === "twilio") && !isAdmin) {
    currentTab = "dashboard";
  }

  const getPageTitle = () => {
    switch (currentTab) {
      case "role_dashboard":
        return {
          title: "Dashboard",
          sub: "Workspace overview, call outcomes & agent activity",
          icon: LayoutDashboard,
        };
      case "dashboard":
        return {
          title: "Calling Console",
          sub: "Standard WebRTC Direct Dialing & Call History",
          icon: PhoneCall,
        };
      case "ai_dialer":
        return {
          title: "AI Voice Agent Dialer",
          sub: "Conversational AI voice dispatching & live telemetry",
          icon: PhoneOutgoing,
        };
      case "voice_agent":
        return {
          title: "AI Voice Agents",
          sub: "Configure, test, and manage your organization's AI voice agents.",
          icon: Bot,
        };
      case "lead_intelligence":
        return {
          title: "Lead Intelligence",
          sub: "Organization-wide interested prospects, callback requests & post-call AI insights",
          icon: Sparkles,
        };
      case "campaigns":
        return {
          title: "Outbound Campaigns",
          sub: "Automated dialer scheduler, audience queues & AI voice dispatching",
          icon: Megaphone,
        };
      case "prospects":
        return {
          title: "Contacts & Leads",
          sub: "Unified audience registry, custom attributes, DNC compliance & calling",
          icon: UserCheck,
        };
      case "business_profile":
        return {
          title: "Company Knowledge Base",
          sub: "Business identity, services, office address & working hours for AI calls",
          icon: Building2,
        };
      case "twilio":
        return {
          title: "Phone & Voice",
          sub: "Telephony provider, credentials, active numbers & call routing",
          icon: Sliders,
        };
      case "theme":
        return {
          title: "Theme Studio",
          sub: "White-label design tokens and UI architecture styles",
          icon: Palette,
        };
      case "usage_credits":
        return {
          title: "Usage & Credit Pool",
          sub: "Shared organization talk-time credits, active resource quotas & consumption ledger",
          icon: Coins,
        };
      case "admin":
        return {
          title: "Team Administration",
          sub: "Manage workspace members, roles & credentials",
          icon: Users,
        };
      case "superadmin":
        return {
          title: "Admin Control",
          sub: "Multi-tenant root governance and platform telemetries",
          icon: ShieldAlert,
        };
      default:
        return {
          title: "Dashboard",
          sub: "Workspace overview",
          icon: LayoutDashboard,
        };
    }
  };

  const pageMeta = getPageTitle();
  const HeaderIcon = pageMeta.icon;

  return (
    <div className="min-h-screen flex bg-[var(--color-background)] text-[var(--color-text)] transition-colors">
      {/* Desktop Sidebar */}
      <div className="hidden md:block">
        <Sidebar
          activeTab={currentTab}
          onTabChange={handleTabSelect}
          collapsed={sidebarCollapsed}
          onToggleCollapse={() => setSidebarCollapsed((prev) => !prev)}
        />
      </div>

      {/* Mobile Drawer Overlay */}
      {mobileSidebarOpen && (
        <div
          className="fixed inset-0 bg-slate-900/40 backdrop-blur-xs z-50 md:hidden flex"
          onClick={() => setMobileSidebarOpen(false)}
        >
          <div
            className="w-64 h-full bg-[var(--color-surface)]"
            onClick={(e) => e.stopPropagation()}
          >
            <Sidebar
              activeTab={currentTab}
              onTabChange={(tab) => {
                handleTabSelect(tab);
                setMobileSidebarOpen(false);
              }}
              collapsed={false}
              onToggleCollapse={() => setMobileSidebarOpen(false)}
            />
          </div>
        </div>
      )}

      {/* Main Content Area */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Top Header Bar */}
        <header className="h-14 border-b border-[var(--color-border)] bg-[var(--color-surface)] px-4 sm:px-6 flex items-center justify-between sticky top-0 z-20 shadow-2xs">
          <div className="flex items-center gap-3">
            {/* Mobile Sidebar Hamburger Toggle */}
            <button
              type="button"
              onClick={() => setMobileSidebarOpen(true)}
              className="md:hidden p-1.5 rounded-[var(--radius-main,0.375rem)] border border-[var(--color-border)] bg-[var(--color-surface-muted)] text-[var(--color-heading)] hover:bg-[var(--color-surface)] cursor-pointer"
              aria-label="Open navigation menu"
            >
              <Menu className="w-4 h-4" />
            </button>

            {/* Breadcrumb Header */}
            <div className="flex items-center gap-2">
              <HeaderIcon className="w-4 h-4 text-[var(--color-muted)] hidden sm:block" />
              <div className="flex items-center gap-1.5 text-xs text-[var(--color-muted)]">
                <span className="font-medium text-[var(--color-heading)]">{pageMeta.title}</span>
                <span className="opacity-40 hidden sm:inline">&bull;</span>
                <span className="hidden sm:inline text-[11px]">{pageMeta.sub}</span>
              </div>
            </div>
          </div>

          {/* Right Status Indicators */}
          <div className="flex items-center gap-2.5">
            {/* Header Battery/Charging Credit Gauge Pill */}
            <HeaderCreditWidget
              creditStatus={creditStatus}
              onNavigateToDashboard={() => handleTabSelect("usage_credits")}
            />

            {/* Tenant Organization */}
            <div className="hidden sm:flex items-center gap-1.5 px-2.5 py-1 rounded border border-[var(--color-border)] bg-[var(--color-surface-muted)] text-xs text-[var(--color-muted)]">
              <span className="w-1.5 h-1.5 rounded-full bg-[var(--color-success)]" />
              <span>Org: <strong className="text-[var(--color-heading)] font-medium">{draftTheme.identity.org_name || user.org_name || "AI Voice Platform"}</strong></span>
            </div>
          </div>
        </header>

        {/* Organization Credit Low/Exhausted Warning Banner */}
        <LowCreditBanner
          status={creditStatus?.status || "healthy"}
          remainingMinutes={creditStatus?.remaining_minutes || 0}
          totalMinutes={creditStatus?.total_credits_minutes || 0}
          onNavigateToDashboard={() => handleTabSelect("usage_credits")}
        />

        {/* Dynamic Route View - Full Width & Fully Responsive */}
        <main className="flex-1 w-full max-w-full px-3 sm:px-5 lg:px-7 py-4 sm:py-6 text-left">
          <Routes>
            {/* Root Redirect to Scoped Workspace */}
            <Route path="/" element={<Navigate to={`/${userOrgId}/overview`} replace />} />

            {/* Platform SuperAdmin Route */}
            <Route
              path="/superadmin"
              element={isSuperAdmin ? <SuperAdminPanel /> : <Navigate to={`/${userOrgId}/overview`} replace />}
            />

            {/* Scoped Organization Routes (/:orgId/...) */}
            <Route
              path="/:orgId/overview"
              element={
                <RoleDashboardPage
                  onNavigateTab={(tab) => handleTabSelect(tab as NavTab)}
                  onStartDialer={(phone) => handleTabSelect("ai_dialer")}
                  onNavigateTenant={(tenantId) => navigate(`/${tenantId}/overview`)}
                />
              }
            />
            <Route
              path="/:orgId/dashboard"
              element={<Navigate to={`/${effectiveOrgId}/overview`} replace />}
            />
            <Route
              path="/:orgId/calling-console"
              element={<DashboardView onNavigateSettings={() => handleTabSelect("twilio")} />}
            />
            <Route
              path="/:orgId/dialer"
              element={
                <AIAgentDialerView
                  initialAgentId={activeDialerAgentId}
                  onNavigateSettings={() => handleTabSelect("twilio")}
                  onNavigateAgents={() => handleTabSelect("voice_agent")}
                />
              }
            />
            <Route path="/:orgId/ai-dialer" element={<Navigate to={`/${effectiveOrgId}/dialer`} replace />} />
            <Route
              path="/:orgId/agents"
              element={
                <AgentManagementView
                  onNavigateToDialer={(agentId) => {
                    setActiveDialerAgentId(agentId);
                    handleTabSelect("ai_dialer");
                  }}
                  onEditorDirtyChange={(isDirty, handleSaveDraft, handleDiscard) => {
                    setIsAgentEditorDirty(isDirty);
                    setSaveDraftFn(() => handleSaveDraft);
                    setDiscardDraftFn(() => handleDiscard);
                  }}
                />
              }
            />
            <Route path="/:orgId/voice-agents" element={<Navigate to={`/${effectiveOrgId}/agents`} replace />} />
            <Route path="/:orgId/lead-intelligence" element={<LeadIntelligenceView />} />
            <Route path="/:orgId/leads" element={<Navigate to={`/${effectiveOrgId}/lead-intelligence`} replace />} />
            <Route path="/:orgId/opportunities" element={<Navigate to={`/${effectiveOrgId}/lead-intelligence`} replace />} />
            <Route path="/:orgId/lead-insights" element={<Navigate to={`/${effectiveOrgId}/lead-intelligence`} replace />} />
            <Route
              path="/:orgId/campaigns"
              element={
                <CampaignsView
                  onEditorDirtyChange={(isDirty, handleSaveDraft, handleDiscard) => {
                    setIsCampaignEditorDirty(isDirty);
                    setSaveDraftFn(() => handleSaveDraft);
                    setDiscardDraftFn(() => handleDiscard);
                  }}
                />
              }
            />
            <Route path="/:orgId/prospects" element={<ProspectsView />} />
            <Route path="/:orgId/contacts" element={<Navigate to={`/${effectiveOrgId}/prospects`} replace />} />
            <Route path="/:orgId/knowledge" element={<BusinessProfileView />} />
            <Route path="/:orgId/company-profile" element={<Navigate to={`/${effectiveOrgId}/knowledge`} replace />} />
            <Route path="/:orgId/usage-credits" element={<UsageDashboardView />} />
            <Route path="/:orgId/credits" element={<Navigate to={`/${effectiveOrgId}/usage-credits`} replace />} />
            <Route path="/:orgId/usage" element={<Navigate to={`/${effectiveOrgId}/usage-credits`} replace />} />
            <Route
              path="/:orgId/phone-settings"
              element={isAdmin ? <TelephonySettingsView /> : <Navigate to={`/${effectiveOrgId}/dashboard`} replace />}
            />
            <Route path="/:orgId/twilio" element={<Navigate to={`/${effectiveOrgId}/phone-settings`} replace />} />
            <Route
              path="/:orgId/theme"
              element={isAdmin ? <ThemeStudioView /> : <Navigate to={`/${effectiveOrgId}/dashboard`} replace />}
            />
            <Route
              path="/:orgId/team"
              element={isAdmin ? <AdminPanel /> : <Navigate to={`/${effectiveOrgId}/dashboard`} replace />}
            />
            <Route path="/:orgId/admin" element={<Navigate to={`/${effectiveOrgId}/team`} replace />} />
            <Route
              path="/:orgId/superadmin"
              element={isSuperAdmin ? <SuperAdminPanel /> : <Navigate to={`/${effectiveOrgId}/dashboard`} replace />}
            />

            {/* Legacy Flat Route Redirections (Forwarding to scoped organization URLs) */}
            <Route path="/overview" element={<Navigate to={`/${userOrgId}/overview`} replace />} />
            <Route path="/dashboard" element={<Navigate to={`/${userOrgId}/overview`} replace />} />
            <Route path="/calling-console" element={<Navigate to={`/${userOrgId}/calling-console`} replace />} />
            <Route path="/dialer" element={<Navigate to={`/${userOrgId}/dialer`} replace />} />
            <Route path="/ai-dialer" element={<Navigate to={`/${userOrgId}/dialer`} replace />} />
            <Route path="/agents" element={<Navigate to={`/${userOrgId}/agents`} replace />} />
            <Route path="/voice-agents" element={<Navigate to={`/${userOrgId}/agents`} replace />} />
            <Route path="/lead-intelligence" element={<Navigate to={`/${userOrgId}/lead-intelligence`} replace />} />
            <Route path="/leads" element={<Navigate to={`/${userOrgId}/lead-intelligence`} replace />} />
            <Route path="/opportunities" element={<Navigate to={`/${userOrgId}/lead-intelligence`} replace />} />
            <Route path="/lead-insights" element={<Navigate to={`/${userOrgId}/lead-intelligence`} replace />} />
            <Route path="/campaigns" element={<Navigate to={`/${userOrgId}/campaigns`} replace />} />
            <Route path="/prospects" element={<Navigate to={`/${userOrgId}/prospects`} replace />} />
            <Route path="/contacts" element={<Navigate to={`/${userOrgId}/prospects`} replace />} />
            <Route path="/knowledge" element={<Navigate to={`/${userOrgId}/knowledge`} replace />} />
            <Route path="/company-profile" element={<Navigate to={`/${userOrgId}/knowledge`} replace />} />
            <Route path="/usage-credits" element={<Navigate to={`/${userOrgId}/usage-credits`} replace />} />
            <Route path="/credits" element={<Navigate to={`/${userOrgId}/usage-credits`} replace />} />
            <Route path="/usage" element={<Navigate to={`/${userOrgId}/usage-credits`} replace />} />
            <Route path="/phone-settings" element={<Navigate to={`/${userOrgId}/phone-settings`} replace />} />
            <Route path="/twilio" element={<Navigate to={`/${userOrgId}/phone-settings`} replace />} />
            <Route path="/theme" element={<Navigate to={`/${userOrgId}/theme`} replace />} />
            <Route path="/team" element={<Navigate to={`/${userOrgId}/team`} replace />} />
            <Route path="/admin" element={<Navigate to={`/${userOrgId}/team`} replace />} />

            {/* Catch-all Wildcard Route */}
            <Route path="*" element={<Navigate to={`/${effectiveOrgId}/overview`} replace />} />
          </Routes>
        </main>

        {/* Unsaved Agent / Campaign Navigation Confirmation Modal */}
        <Modal
          isOpen={showNavConfirmModal}
          onClose={() => setShowNavConfirmModal(false)}
          title={navConfirmSource === "campaign" ? "Unsaved Campaign Setup" : "Unsaved Voice Agent Changes"}
          maxWidth="sm"
        >
          <div className="space-y-4 text-xs">
            <div className="p-3 bg-[var(--color-warning-subtle)] border border-[var(--color-warning)]/30 rounded-[var(--radius-main,0.375rem)] flex items-start gap-2.5">
              <AlertCircle className="w-4 h-4 text-[var(--color-warning)] shrink-0 mt-0.5" />
              <div className="space-y-1">
                <p className="font-semibold text-[var(--color-heading)]">
                  Are you sure you want to leave this page?
                </p>
                <p className="text-[var(--color-muted)] leading-relaxed">
                  {navConfirmSource === "campaign"
                    ? "Your campaign setup has unsaved changes. Would you like to save this campaign as a draft before navigating away, or discard your current setup?"
                    : "Your voice agent changes are not saved yet. Would you like to save this as a draft before navigating away, or discard your current edits?"}
                </p>
              </div>
            </div>

            <div className="flex flex-col sm:flex-row items-center justify-end gap-2 pt-2 border-t border-[var(--color-border)]">
              <Button
                variant="ghost"
                size="sm"
                onClick={() => {
                  setShowNavConfirmModal(false);
                  setPendingTargetRoute(null);
                }}
                className="w-full sm:w-auto cursor-pointer"
              >
                Keep Editing
              </Button>
              <Button
                variant="danger"
                size="sm"
                onClick={() => {
                  if (discardDraftFn) discardDraftFn();
                  setShowNavConfirmModal(false);
                  setIsAgentEditorDirty(false);
                  setIsCampaignEditorDirty(false);
                  if (pendingTargetRoute) navigate(pendingTargetRoute);
                  setPendingTargetRoute(null);
                }}
                className="w-full sm:w-auto cursor-pointer"
              >
                Discard &amp; Leave
              </Button>
              <Button
                variant="primary"
                size="sm"
                onClick={async () => {
                  if (saveDraftFn) {
                    await saveDraftFn();
                  }
                  setShowNavConfirmModal(false);
                  setIsAgentEditorDirty(false);
                  setIsCampaignEditorDirty(false);
                  if (pendingTargetRoute) navigate(pendingTargetRoute);
                  setPendingTargetRoute(null);
                }}
                leftIcon={<Save className="w-3.5 h-3.5" />}
                className="w-full sm:w-auto cursor-pointer font-semibold"
              >
                Save Draft &amp; Leave
              </Button>
            </div>
          </div>
        </Modal>

        {/* Credit Limit Exceeded Direct Professional Modal */}
        <CreditExhaustedModal
          isOpen={showCreditExhaustedModal}
          onClose={() => {
            setShowCreditExhaustedModal(false);
            setCreditExhaustedMessage(null);
          }}
          creditStatus={creditStatus}
          customMessage={creditExhaustedMessage}
          onNavigateToDashboard={() => handleTabSelect("usage_credits")}
        />

        {/* Minimal Footer */}
        {/* <footer className="bg-[var(--color-surface)]/60 border-t border-[var(--color-border)] px-4 sm:px-6 py-3 text-xs text-[var(--color-muted)] flex flex-col sm:flex-row justify-between items-center gap-2">
          <div>
            &copy; 2026 {draftTheme.identity.org_name || (user.org_name || "AI Voice Platform")}. All rights reserved.
          </div>
          <div className="flex items-center gap-2.5 text-[11px] opacity-75">
            <span>Multi-Tenant Architecture</span>
            <span>&bull;</span>
            <span>WebRTC Gateway v2.11</span>
          </div>
        </footer> */}
      </div>
    </div>
  );
}

export function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <ThemeProvider>
          <MainContent />
          <Toaster
            position="top-right"
            richColors
            closeButton
            toastOptions={{
              duration: 4000,
              className: "text-xs font-sans shadow-lg border border-[var(--color-border)] rounded-[var(--radius-main,0.375rem)]"
            }}
          />
        </ThemeProvider>
      </AuthProvider>
    </BrowserRouter>
  );
}

export default App;
