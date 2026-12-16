import { FC, useState } from "react";
import {
  DialogButton,
  Focusable,
  PanelSection,
  PanelSectionRow,
  staticClasses,
} from "@decky/ui";
import { definePlugin } from "@decky/api";
import { FaRobot } from "react-icons/fa";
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

  const renderTabRow = (tabs: TabDef[]) => (
    <Focusable
      flow-children="row"
      style={{
        display: "flex",
        flexDirection: "row",
        gap: "6px",
        width: "100%",
        marginBottom: "6px",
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
              background: isActive ? "#1a9fff" : "rgba(255, 255, 255, 0.08)",
              color: isActive ? "#ffffff" : "rgba(255, 255, 255, 0.85)",
              border: isActive
                ? "1px solid #66c0f4"
                : "1px solid rgba(255, 255, 255, 0.12)",
              borderRadius: "4px",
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
      {activeTab === "setup" && <ModelSetupView />}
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
