---
title: Who can use the mint, and who can run it?
description: How Clear lets wallets and treasurers use a mint while keeping its administrative controls inside the operator’s environment.
---

# Who can use the mint, and who can run it?

A community food program wants to issue 100 grocery credits. A family
needs a way to receive them. The treasurer needs a way to approve them.
The person looking after the server needs a way to keep the mint running.

**Who needs to log in to the server?** In a program with a delegated
treasurer, only the person administering it.

## The public service plane

This is the part of Clear that wallets and treasurers reach over the
network. Here is how the food program could use it.

1. **The wallet asks for 100 credits.** Clear creates a request called a
   quote. At this point the family has received no new credits.
2. **The treasurer signs an approval.** Clear checks that the treasurer
   has authority for this program, that issuance is enabled and that the
   approval has not already been used. The treasurer’s private key stays
   with the treasurer.
3. **The wallet collects the Mint Notes.** Clear records the issuance
   once. The family can use its credits at participating shops.

Anyone who can reach the service can ask for a quote. Knowing the web
address gives someone no power to approve it.

## The privileged management plane

This is where an authorized operator can check the mint’s status, set up
a treasurer or enable treasury operations after the required checks.

In Clear’s standard deployment, the operator signs in to the organization’s
server environment and runs a command-line tool called `clear-root`.
It talks to a private service inside the operator’s container. The public
wallet service has no operator routes.

An institution can use its existing staff accounts, sign-in requirements
and access records to control who gets this far. Clear also checks a
separate operator credential. The institution needs its own access
records to identify the person who used that shared credential.

## Why keep these paths separate?

A treasurer working from a community office can approve a grocery
program’s request without getting the credentials to administer the
mint. If the program adds another shop, the shop can accept Mint Notes
without receiving either the operator’s credentials or the treasurer’s
private key.

## How much separation exists today?

Clear already separates the public and administrative interfaces.
The current pilot still allows a privileged local operator to authorize
issuance. Both services also share sensitive credentials and storage.
Protecting the server remains essential. Further work is needed to
limit what a compromised public service could access.

[How Clear is governed](governance.md) ·
[Security and deployment limits](security.md) ·
[Technical design and verification checklist](https://github.com/trbouma/clear/blob/main/docs/PUBLIC-SERVICE-AND-PRIVILEGED-MANAGEMENT-PLANES.md)
