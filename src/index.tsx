import { FC, useEffect, useState } from "react";
import {
  DialogButton,
  Focusable,
  PanelSection,
  PanelSectionRow,
  staticClasses,
} from "@decky/ui";
import { definePlugin } from "@decky/api";
import { FaRobot } from "react-icons/fa";
import tokensCss from "./styles/tokens.css";
import { getSetupCompleted } from "./api";
import { SetupWizard } from "./components/SetupWizard";
import { StatusAndVoice } from "./components/StatusAndVoice";
import { SuggestionsPanel } from "./components/SuggestionsPanel";
import { ModelSetupView } from "./components/ModelSetupView";
import { PermissionsChecklist } from "./components/PermissionsChecklist";
import { AuditLogView } from "./components/AuditLogView";

type TabId = "voice" | "suggestions" | "permissions" | "setup" | "audit";

interface TabDef {
  id: TabId;
  label: string;
}

const TOP_ROW_TABS: TabDef[] = [
  { id: "voice", label: "Status" },
  { id: "suggestions", label: "Suggestions" },
  { id: "permissions", label: "Permissions" },
];

const BOTTOM_ROW_TABS: TabDef[] = [
  { id: "setup", label: "Model Setup" },
  { id: "audit", label: "Audit Log" },
];

const Content: FC = () => {
  const [activeTab, setActiveTab] = useState<TabId>("voice");
  const [setupCompleted, setSetupCompleted] = useState<boolean | null>(null);

  useEffect(() => {
    getSetupCompleted()
      .then((res) => setSetupCompleted(Boolean(res.setup_completed)))
      .catch((err) => {
        console.error("Failed to read setup_completed:", err);
        setSetupCompleted(true);
      });
  }, []);

  if (setupCompleted === false) {
    return (
      <div>
        <style>{tokensCss}</style>
        <SetupWizard onComplete={() => setSetupCompleted(true)} />
      </div>
    );
  }

  const renderTabRow = (tabs: TabDef[]) => (
    <Focusable
      flow-children="row"
      style={{
        display: "flex",
        flexDirection: "row",
        gap: "var(--gaiben-space-sm)",
        width: "100%",
        marginBottom: "var(--gaiben-space-sm)",
      }}
    >
      {tabs.map((tab) => {
        const isActive = activeTab === tab.id;
        return (
          <DialogButton
            key={tab.id}
            onClick={() => setActiveTab(tab.id)}
            style={{
              flex: 1,
              minWidth: 0,
              padding: "6px 4px",
              fontSize: "11px",
              fontWeight: isActive ? 700 : 500,
              lineHeight: "14px",
              textAlign: "center",
              whiteSpace: "nowrap",
              overflow: "hidden",
              textOverflow: "ellipsis",
              background: isActive ? "var(--gaiben-accent)" : "var(--gaiben-bg-button)",
              color: isActive ? "var(--gaiben-text-primary)" : "var(--gaiben-text-muted)",
              border: isActive
                ? "1px solid var(--gaiben-accent-border)"
                : "1px solid var(--gaiben-border-subtle)",
              borderRadius: "var(--gaiben-radius-sm)",
            }}
          >
            {tab.label}
          </DialogButton>
        );
      })}
    </Focusable>
  );

  return (
    <div>
      <style>{tokensCss}</style>
      <PanelSection>
        <PanelSectionRow>
          <div style={{ width: "100%", paddingTop: "2px" }}>
            {renderTabRow(TOP_ROW_TABS)}
            {renderTabRow(BOTTOM_ROW_TABS)}
          </div>
        </PanelSectionRow>
      </PanelSection>

      {activeTab === "voice" && <StatusAndVoice />}
      {activeTab === "suggestions" && <SuggestionsPanel />}
      {activeTab === "permissions" && <PermissionsChecklist />}
      {activeTab === "setup" && (
        <ModelSetupView onResetToWizard={() => setSetupCompleted(false)} />
      )}
      {activeTab === "audit" && <AuditLogView />}
    </div>
  );
};

export default definePlugin(() => {
  return {
    name: "gAIben",
    titleView: <div className={staticClasses.Title}>gAIben</div>,
    content: <Content />,
    icon: <FaRobot />,
    onDismount() {
      console.log("gAIben frontend unmounted");
    },
  };
});
