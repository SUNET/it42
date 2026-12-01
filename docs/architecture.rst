=============
Architecture
=============

This is the initial explanation of the project architecture. We will improve
this document as we follow along in the development cycle. This is right now in
Proof of Concept / pilot stage. We are trying out various technical and process
designs and decisions in this phase.

Technologies used
------------------

- Python is the primary programming language
- Django as the web framework
- Containers for separation of services/microservices
- RabbitMQ as message bus
- Redis for cache
- Caddy as web server


Separation of services in zones
--------------------------------

The services are split accross various zones for clear separation, and they are
only allowed to talk over gated RabbitMQ events (acts like diods).


.. list-table::
   :header-rows: 1
   :widths: 20 80

   * - Zone
     - What it owns
   * - `Core <src/it42/core/>`_
     - The public catalogue of calls, applicant profiles and documents, private
       drafts, and the applicant's copy of each submitted application.
   * - `Funding organisation <src/it42/org/>`_
     - One database per funder holds its grants, received applications, review
       panels, assessments and funding decisions. Its staff and reviewer sites
       share that database. Staff membership, panel seats and assignments govern
       access. This is deployed for each funder on separate subdomains.
   * - `Research organisation <src/it42/ro/>`_
     - One sign-off site and database serve the participating research
       organisations. Each user's organisation and role determine which
       signature requests they can see and sign.


This sepration allows us to have clear owners of data in various zones.
The hosting organization still owns the infrastrucutre and are responsible
of maintaining and backups etc. They are also the designated owner of the
`Core` zone. But, the data there is owned by the indivutual applicants.
Not all stored data are passed to the `funders` or to the `research
organizations`, only the selected part during the form submission by the
application are sent over via gated RabbitMQ to the next zone.

Each funding organization and their designated reviewers shares the same
database/redis.

Even though this means duplication of data in various zones, but we also have
separation. If the core zone ever gets broken into, then that server has only
the information from applicants, but no other data, and it will not have any
access to any of the `funders'` information. The same goes to the separation of
various funders.


Message flow between zones
--------------------------

.. list-table:: Cross-zone message flows
   :header-rows: 1
   :widths: 20 20 60

   * - Sender
     - Receiver
     - Information
   * - Funder
     - Core
     - Published calls
   * - Core
     - Funder
     - Submitted applications and answers
   * - Funder
     - Research organisation
     - Sign-off requests
   * - Research organisation
     - Core
     - Sign-off decisions
   * - Core
     - Funder
     - Validated and relayed sign-off decisions
   * - Funder
     - Core
     - Receipt, questions and status updates


Authentication
---------------

The system will depend on `edugain <https://edugain.org>`_ and `Sweden Connect
<https://www.swedenconnect.se/en>`_ for authentication. There will be no local
password based user accounts, only SSO. We have support for both OIDC (via
federation) and SAML federation. We will use `Tunnelbana
<https://sunet.github.io/tunnelbana>`_ as the identity proxy in production
deployments for the same.

Various user roles and systems they access
------------------------------------------

.. list-table::
   :header-rows: 1
   :widths: 20 80

   * - User
     - Has access to system
   * - Applicants
     - Anyone who logins via SSO to the core zone (say https://it42.labb.sunet.se)
   * - Funders
     - After first login, own administration gives access to funders zone.
   * - Reviewers
     - After funder administrator allows access, different sub-domain / zone for different funding organization.
   * - Research Organization employees
     - Only to `ro` zone, where they can work on the system to accept/deny/sign various applications related to grant calls.


LLM based service
-----------------

The initial LLM based service is to find possible related open calls
for the applicants. We deploy small models on our own hardware and the
system provides the possible suggestions based on the applicant
profile.

API / MCP service
-----------------

The system will have proper API / MCP access to various parts based on roles.
We will use `Django Ninja` for the API.


Development guide
------------------

Usage of LLMs are allowed, but we sign every commit with hardware bound
OpenPGP keys, and future releases / tags will also be signed. 

Except pilot time development/testing, all deployments will use fully
automated `multiverse <https://github.com/SUNET/multiverse>`_ based ops
repo. 



















