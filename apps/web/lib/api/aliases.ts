import type { components } from "./types";

type Schemas = components["schemas"];

export type UserInfo = Schemas["UserInfo"];
export type LoginResponse = Schemas["LoginResponse"];
export type ChangePasswordRequest = Schemas["ChangePasswordRequest"];

export type CustomerCard = Schemas["CustomerCardOut"];
export type CustomerCardCreate = Schemas["CustomerCardCreate"];
export type CustomerCardUpdate = Schemas["CustomerCardUpdate"];
export type CustomerCardPage = Schemas["CustomerCardPage"];

export type VisitPlan = Schemas["VisitPlanOut"];
export type VisitPlanCreate = Schemas["VisitPlanCreate"];
export type VisitPlanUpdate = Schemas["VisitPlanUpdate"];
export type VisitPlanPage = Schemas["VisitPlanPage"];

export type VisitRecord = Schemas["VisitRecordOut"];
export type VisitRecordCreate = Schemas["VisitRecordCreate"];
export type VisitRecordPage = Schemas["VisitRecordPage"];

export type ApiKey = Schemas["ApiKeyView"];
export type ApiKeyCreated = Schemas["ApiKeyCreatedView"];
export type ApiKeyList = Schemas["ApiKeyListResponse"];

export type RouteRequest = Schemas["RouteRequest"];
export type RouteResponse = Schemas["RouteResponse"];

export type ResearchRequest = Schemas["ResearchRequest"];
export type ResearchReport = Schemas["ResearchReportOut"];
export type ResearchReportPage = Schemas["ResearchReportPage"];

export type CopywritingRequest = Schemas["CopywritingRequest"];
export type CopywritingResult = Schemas["CopywritingOut"];
export type CopywritingPage = Schemas["CopywritingPage"];

export type ModelOut = Schemas["ModelOut"];
export type TaskOut = Schemas["TaskOut"];
export type FileMeta = Schemas["FileMeta"];
export type FileMetaPage = Schemas["FileMetaPage"];

export type VideoJobCreate = Schemas["VideoJobCreate"];
export type VideoJobCreated = Schemas["VideoJobCreated"];
export type VideoJob = Schemas["VideoJobOut"];
export type VideoJobDetail = Schemas["VideoJobDetail"];
export type VideoJobPage = Schemas["VideoJobPage"];
export type VideoInput = Schemas["VideoInputOut"];
export type SubtitleTiming = Schemas["SubtitleTimingOut"];
export type VideoCue = Schemas["VideoCueOut"];
export type TTSOptions = Schemas["TTSOptionsOut"];
export type TTSVoice = Schemas["TTSVoiceOut"];
export type StoryboardPlan = Schemas["StoryboardPlanOut"];
export type StoryboardShot = Schemas["StoryboardShotOut"];
export type ImageSelection = Schemas["ImageSelectionOut"];

export type OrchestrationRunCreate = Schemas["OrchestrationRunCreate"];
export type OrchestrationRunCreated = Schemas["OrchestrationRunCreated"];
export type OrchestrationRun = Schemas["OrchestrationRunOut"];
export type OrchestrationRunDetail = Schemas["OrchestrationRunDetail"];
export type OrchestrationRunPage = Schemas["OrchestrationRunPage"];
export type OrchestrationStep = Schemas["OrchestrationStepOut"];
export type SourceSnapshot = Schemas["SourceSnapshotOut"];
export type SourceCustomer = Schemas["SourceCustomerOut"];
export type SourceVisit = Schemas["SourceVisitOut"];

export type VisitStatus = "planned" | "visited" | "cancelled";

export type SalesActionPlanRequest = Schemas["SalesActionPlanRequest"];
export type SalesActionPlanResponse = Schemas["SalesActionPlanResponse"];
export type SalesActionConfirmResponse = Schemas["SalesActionConfirmResponse"];
export type SalesActionCancelResponse = Schemas["SalesActionCancelResponse"];
export type SalesActionPreviewItem = Schemas["SalesActionPreviewItem"];
export type SalesActionCandidate = Schemas["SalesActionCandidate"];
export type Intent =
  | "sales"
  | "research"
  | "copywriting"
  | "video"
  | "orchestration"
  | "query"
  | "general";
