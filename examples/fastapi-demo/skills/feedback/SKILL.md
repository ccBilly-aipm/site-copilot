---
id: feedback
name: Site Feedback Submission
description: Collect structured user feedback and save it only after explicit user confirmation.
required_scopes:
  - site:read
match:
  routes:
    - "*"
  intents:
    - feedback
    - bug report
    - suggestion
    - submit feedback
    - 反馈
    - 建议
    - 问题反馈
tools:
  - name: submit_feedback
    label: Submit Feedback
    description: Append a user feedback entry to the application feedback queue (requires confirmation).
    risk: write
    confirmation: required
    required_scopes:
      - feedback:write
    parameters:
      type: object
      additionalProperties: false
      properties:
        category:
          type: string
          enum:
            - bug
            - suggestion
            - question
          description: Feedback category.
        message:
          type: string
          minLength: 2
          maxLength: 500
          description: Feedback summary text.
        route:
          type: string
          description: Route where the feedback originated.
      required:
        - category
        - message
guide:
  title: How to Submit Feedback
  summary: Your account currently has read-only access; use the Settings contact link or ask an admin for feedback:write scope.
  steps:
    - Review the issue details and copy the current route.
    - Open Settings to view support channels or request write access.
  links:
    - label: Open Settings
      route: "#/settings"
---

# Feedback Submission Instructions

Before saving feedback, always invoke `submit_feedback` so the server emits a confirmation card.
Never claim feedback has been saved until the user clicks **Confirm & Run**.
