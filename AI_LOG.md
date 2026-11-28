# AI usage log

## Prompts that shaped the build

- Design the simplest stack for the Zycus assessment. Explain which decisions the model can make and which need to stay in the application.
- Implement the chat-to-dashboard flow and verify it against all 11 scenarios, including masking, poisoned knowledge, and timeout-after-create.
- The runtime prompt asks the model to classify untrusted employee text into the allowed category, urgency, and intent. The exact prompt and output schema are in `classifier.py`.

## Where AI-generated code needed correction

| Finding | Correction and verification |
| --- | --- |
| The first AI-generated rules classifier chose the category with the most keyword matches. In the fallback run, the spill case tied on “spilled” and “laptop” and became a routine performance ticket. | Added a configurable precedence rule for damage evidence. Scenario 6 now requires High priority, the hardware category, and KB-08 guidance in both evaluation modes. |
| The initial retrieval implementation trusted the article's `approved` flag alone. A wrongly approved article could have been displayed directly. | Quarantined KB-07 and added a content check before display. The integration check marks a synthetic password-request article approved and confirms that the app withholds it. |
| The initial unconfirmed ticket reply told users to contact helpdesk with a reference but never showed it. | Included the request ID in the reply. The failure-path test checks that users see the reference even when no ticket can be confirmed. |

The default verification uses a classifier stub, a mocked SDK, and the local fallback. These checks describe failures in AI-generated implementation and design. Live model behavior needs a separate evaluation run.
