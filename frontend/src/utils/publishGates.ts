import type { CampaignDetail } from '../types';

export const X_CHAR_LIMIT = 280;

export interface PublishGates {
  overLimitCount: number;
  overLimit: boolean;
  safetyBlocked: boolean;
  safetyPassed: boolean;
  isHumanApproved: boolean;
  isReadyToPublish: boolean;
  canAutoApproveOnPublish: boolean;
  canPublish: boolean;
  showApprovalControls: boolean;
  showPublishGateHint: boolean;
}

export function computePublishGates(
  campaign: CampaignDetail | null,
  posts: readonly string[],
  publishing: boolean,
  reviewing: boolean,
): PublishGates {
  if (!campaign) {
    return {
      overLimitCount: 0,
      overLimit: false,
      safetyBlocked: false,
      safetyPassed: false,
      isHumanApproved: false,
      isReadyToPublish: false,
      canAutoApproveOnPublish: false,
      canPublish: false,
      showApprovalControls: false,
      showPublishGateHint: false,
    };
  }

  const overLimitCount = posts.filter((p) => p.length > X_CHAR_LIMIT).length;
  const overLimit = overLimitCount > 0;
  const safetyBlocked = campaign.safety?.recommended_action === 'block';
  const safetyPassed = Boolean(campaign.safety?.passed);
  const isHumanApproved = Boolean(campaign.human_approved);
  const isReadyToPublish = isHumanApproved && safetyPassed;
  const canAutoApproveOnPublish =
    campaign.status === 'awaiting_review' && safetyPassed;

  const isActiveWorkflow =
    campaign.status === 'running' || campaign.status === 'awaiting_topic';

  const canPublish =
    posts.length > 0 &&
    !overLimit &&
    !safetyBlocked &&
    !publishing &&
    !reviewing &&
    !isActiveWorkflow &&
    (isReadyToPublish || canAutoApproveOnPublish);

  const showApprovalControls = posts.length > 0 && !isActiveWorkflow;

  const showPublishGateHint =
    !canPublish &&
    !publishing &&
    !reviewing &&
    posts.length > 0 &&
    !safetyBlocked &&
    !overLimit &&
    !isActiveWorkflow;

  return {
    overLimitCount,
    overLimit,
    safetyBlocked,
    safetyPassed,
    isHumanApproved,
    isReadyToPublish,
    canAutoApproveOnPublish,
    canPublish,
    showApprovalControls,
    showPublishGateHint,
  };
}
