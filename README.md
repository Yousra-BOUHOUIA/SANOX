# SanoX — AI-Assisted Medical Pre-Consultation

## Project Overview

SanoX is an AI-assisted medical pre-consultation system designed for the Algerian healthcare context. It aims to help collect and organize patient information before a medical visit, so that healthcare professionals can spend less time gathering basic history and have a structured summary available.

The system is designed to work with Algerian patients using Darija and Arabizi, including mixed-language responses. It prepares a structured patient record and a French clinical summary for the physician.

SanoX is intended to support healthcare professionals. It does not diagnose conditions or prescribe treatments, and it has not yet been clinically validated. Clinical interpretation and medical decisions remain the responsibility of the physician.

## Problems Addressed

- **Time-consuming patient intake:** Doctors may spend valuable consultation time collecting and organizing basic patient history.
- **Language barriers:** General-purpose AI solutions may not handle Algerian Darija, Arabizi, and mixed-language conversations reliably.
- **Data privacy:** Sensitive patient information must remain within approved infrastructure, limiting reliance on external AI services.
- **Medical reliability:** A pre-consultation system must handle patient information carefully and identify situations that require further medical attention.

## Main Objectives

- Make pre-consultation more accessible to Algerian patients.
- Collect relevant patient information through a guided conversation.
- Adapt follow-up questions to the information already provided.
- Organize patient responses into a structured record.
- Prepare a French clinical summary for the physician.
- Apply safety checks and forward relevant alerts or questions for medical review.
- Support local deployment using open-source technologies.

## How It Works

At a high level, SanoX follows a consultation workflow:

1. **Patient input:** The patient provides profile information and describes their symptoms in Darija, Arabizi, or mixed language.
2. **Consultation control:** The system manages the conversation, selects the next step, and applies safety constraints.
3. **Language processing:** The system communicates with the patient and extracts relevant information from their responses.
4. **Information validation:** Extracted information is checked before it is used in the final record.
5. **Output generation:** The system prepares a structured patient record and a French clinical summary.
6. **Medical review:** Relevant alerts and forwarded questions can be reviewed by the healthcare professional through the doctor portal.
